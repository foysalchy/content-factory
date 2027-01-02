import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from conftest import dispatch
from content_core import workflow
from content_core.db import owner_session, redis_client
from content_core.models import Job, QueueControl, Source, User, WorkflowRun
from content_pipelines import STEPS
from content_pipelines.base import StepError, StepResult
from content_workers.runner import run_job
from sqlalchemy import delete, func, select, update


@pytest.fixture
def source_id(client, work) -> str:
    """A new video whose first job is waiting."""
    return client.upload(client.project(), b"video")


@pytest.fixture
def steps(monkeypatch):
    for name in STEPS:
        monkeypatch.setitem(STEPS, name, lambda _ctx: StepResult({"ok": True}))
    return lambda name, step: monkeypatch.setitem(STEPS, name, step)


def test_steps_run_in_order(client, source_id, steps):
    seen = []
    for name in ("verify_original", "probe_media", "poster_frame"):
        steps(name, lambda _ctx, name=name: seen.append(name) or StepResult())
        [job_id] = dispatch()
        assert run_job(uuid.UUID(job_id), "w") == "completed"
    assert dispatch() == []
    assert seen == ["verify_original", "probe_media", "poster_frame"]
    assert client.call("GET", f"/sources/{source_id}")["status"] == "ready"


def test_same_job_never_runs_twice(source_id, steps):
    [job_id] = dispatch()
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(run_job(uuid.UUID(job_id), "w")))
        for _ in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results, key=str) == [None] * 5 + ["completed"]


def test_starting_the_same_run_again_returns_it(source_id):
    with owner_session() as session:
        source = session.get(Source, uuid.UUID(source_id))
        first = workflow.start_run(session, "ingest", source)
        assert workflow.start_run(session, "ingest", source).id == first.id
        count = select(func.count()).select_from(WorkflowRun)
        assert session.scalar(count.where(WorkflowRun.source_id == source.id)) == 1


def test_temporary_failure_retries_then_stops(client, source_id, steps):
    def broken(_ctx):
        raise RuntimeError("network down")

    steps("verify_original", broken)
    for _ in range(4):
        [job_id] = dispatch()
        run_job(uuid.UUID(job_id), "w")
    assert dispatch() == []
    job = client.call("GET", f"/jobs/{job_id}")
    assert (job["status"], job["retry_count"], len(job["attempts"])) == ("failed", 3, 4)
    assert "network down" in job["attempts"][0]["error_log"]

    steps("verify_original", lambda _ctx: StepResult())
    client.call("POST", f"/jobs/{job_id}/retry", 204)
    while sent := dispatch():
        run_job(uuid.UUID(sent[0]), "w")
    assert client.call("GET", f"/sources/{source_id}")["status"] == "ready"


def test_job_of_a_dead_worker_runs_again(client, source_id, steps):
    [job_id] = dispatch()
    key = uuid.UUID(job_id)
    with owner_session() as session:
        dead = workflow.claim(session, key, "dead-worker")
        session.commit()
        old = datetime.now(UTC) - timedelta(minutes=5)
        session.execute(update(Job).where(Job.id == key).values(heartbeat_at=old))
        session.commit()
        assert workflow.recover_stale(session) == 1
    assert dispatch() == [job_id]
    with owner_session() as session:
        alive = workflow.claim(session, key, "new-worker")
        session.commit()
        # The first worker comes back late. Its result must not count.
        assert not workflow.beat(session, key, dead.attempt_no, 50)
        assert not workflow.complete(session, key, dead.attempt_no, {"late": True})
        assert workflow.complete(session, key, alive.attempt_no, {"late": False})
        session.commit()
    job = client.call("GET", f"/jobs/{job_id}")
    assert job["result"] == {"late": False}
    assert [a["error_code"] for a in job["attempts"]] == [None, "worker_lost"]


def test_cancel_stops_a_running_job(client, source_id, steps):
    started, stopped = threading.Event(), threading.Event()

    def slow(ctx):
        started.set()
        for _ in range(100):
            stopped.wait(0.1)
            ctx.check()
        raise AssertionError("was not stopped")

    steps("verify_original", slow)
    [job_id] = dispatch()
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(run_job(uuid.UUID(job_id), "w")))
    thread.start()
    started.wait(5)
    client.call("POST", f"/jobs/{job_id}/cancel", 204)
    thread.join(15)
    assert outcome == ["stopped"]
    assert {j["status"] for j in client.jobs(source_id).values()} == {"cancelled"}


def test_permanent_failure_is_not_retried(client, source_id, steps):
    def refuse(_ctx):
        raise StepError("bad_file", "Cannot use this file.")

    steps("verify_original", refuse)
    [job_id] = dispatch()
    run_job(uuid.UUID(job_id), "w")
    assert dispatch() == []
    assert client.call("GET", f"/jobs/{job_id}")["error_message"] == "Cannot use this file."


def test_parallel_steps_release_the_next_step_once(source_id, monkeypatch):
    pipeline = workflow.Pipeline(
        "diamond",
        1,
        (
            workflow.StepDef("a", "media"),
            workflow.StepDef("b", "media"),
            workflow.StepDef("c", "media", ("a", "b")),
        ),
    )
    monkeypatch.setitem(workflow.registry.pipelines, "diamond", pipeline)
    for name in ("a", "b", "c"):
        monkeypatch.setitem(STEPS, name, lambda _ctx: StepResult())
    dispatch()
    for round_no in range(5):
        with owner_session() as session:
            source = session.get(Source, uuid.UUID(source_id))
            run_id = workflow.start_run(session, "diamond", source, {"round": round_no}).id
            session.commit()
        both = dispatch()
        assert len(both) == 2
        threads = [threading.Thread(target=run_job, args=(uuid.UUID(j), "w")) for j in both]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        [last] = dispatch()
        assert run_job(uuid.UUID(last), "w") == "completed"
        with owner_session() as session:
            assert session.get(WorkflowRun, run_id).status == "completed"


def test_paused_queue_waits(client, source_id, steps):
    with owner_session() as session:
        me = uuid.UUID(client.call("GET", "/auth/me")["user_id"])
        session.execute(update(User).where(User.id == me).values(is_platform_admin=True))
        session.commit()
    try:
        client.call("PUT", "/queues/media", 204, json={"paused": True})
        assert dispatch() == []
        [queue] = client.call("GET", "/workers")["queues"]
        assert queue["paused"] and queue["pending"] >= 3
        client.call("PUT", "/queues/media", 204, json={"paused": False})
        assert client.jobs(source_id)["verify_original"]["id"] in dispatch()
    finally:
        with owner_session() as session:
            session.execute(delete(QueueControl))
            session.commit()


def test_changes_are_published(client, source_id, steps):
    org_id = client.call("GET", "/auth/me")["org_id"]
    pubsub = redis_client().pubsub()
    pubsub.subscribe(f"org:{org_id}")
    [job_id] = dispatch()
    run_job(uuid.UUID(job_id), "w")
    messages = []
    while (item := pubsub.get_message(timeout=1)) is not None:
        if item["type"] == "message":
            messages.append(item["data"].decode())
    pubsub.close()
    assert any(job_id in m and '"completed"' in m for m in messages)


def test_lost_messages_are_sent_again(source_id, steps):
    [job_id] = dispatch()
    # Redis lost the message, so no worker ever claims the job.
    with owner_session() as session:
        assert workflow.requeue_pending(session) == 0
        assert workflow.requeue_pending(session, waiting_seconds=0) >= 1
        session.commit()
    assert job_id in dispatch()
