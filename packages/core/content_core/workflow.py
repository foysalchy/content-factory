"""Workflow engine. PostgreSQL owns job state; Celery only carries job ids.

Lock order is always run, then job, so parallel steps of one run cannot deadlock or
miss each other's completion.
"""

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .db import notify
from .models import (
    Job,
    JobAttempt,
    JobDependency,
    OutboxEvent,
    QueueControl,
    Source,
    WorkflowRun,
)
from .settings import get_settings

JOB_READY = "job.ready"
ACTIVE = ("pending", "processing")
RETRYABLE = ("failed", "cancelled", "needs_review")


@dataclass(frozen=True)
class StepDef:
    key: str
    queue: str
    depends_on: tuple[str, ...] = ()
    max_retries: int = 3


@dataclass(frozen=True)
class Pipeline:
    key: str
    version: int
    steps: tuple[StepDef, ...]
    # Runs in the same transaction whenever the run's status changes.
    on_status: Callable[[Session, WorkflowRun], None] | None = None


@dataclass
class Registry:
    pipelines: dict[str, Pipeline] = field(default_factory=dict)

    def add(self, pipeline: Pipeline) -> Pipeline:
        seen: set[str] = set()
        for step in pipeline.steps:
            if not set(step.depends_on) <= seen:
                raise ValueError(f"{pipeline.key}.{step.key} depends on a later step")
            seen.add(step.key)
        self.pipelines[pipeline.key] = pipeline
        return pipeline

    @property
    def queues(self) -> list[str]:
        return sorted({s.queue for p in self.pipelines.values() for s in p.steps})


registry = Registry()


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _notify_job(session: Session, job: Job) -> None:
    notify(
        session,
        job.org_id,
        type="job",
        project_id=job.project_id,
        source_id=job.source_id,
        run_id=job.run_id,
        job_id=job.id,
        status=job.status,
        progress=job.progress,
    )


def _enqueue(session: Session, job: Job, delay: float = 0) -> None:
    due = _now() + timedelta(seconds=delay)
    job.queued_at = due
    session.add(OutboxEvent(topic=JOB_READY, payload={"job_id": str(job.id)}, available_at=due))


def _set_run_status(session: Session, run: WorkflowRun, status: str) -> None:
    if run.status == status:
        return
    run.status = status
    run.finished_at = None if status in ACTIVE else _now()
    pipeline = registry.pipelines.get(run.pipeline_key)
    if pipeline and pipeline.on_status:
        pipeline.on_status(session, run)
    notify(
        session,
        run.org_id,
        type="run",
        project_id=run.project_id,
        source_id=run.source_id,
        run_id=run.id,
        status=status,
    )


def _refresh_run(session: Session, run: WorkflowRun) -> None:
    session.flush()
    statuses = set(session.scalars(select(Job.status).where(Job.run_id == run.id)))
    if "processing" in statuses:
        status = "processing"
    elif "failed" in statuses:
        status = "failed"
    elif "needs_review" in statuses:
        status = "needs_review"
    elif "cancelled" in statuses:
        status = "cancelled"
    elif statuses == {"completed"}:
        status = "completed"
    elif "completed" in statuses:
        status = "processing"
    else:
        status = "pending"
    _set_run_status(session, run, status)


def _lock(session: Session, job_id: uuid.UUID) -> tuple[WorkflowRun, Job] | None:
    run_id = session.scalar(select(Job.run_id).where(Job.id == job_id))
    if run_id is None:
        return None
    options = {"populate_existing": True}
    run = session.scalar(
        select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update(),
        execution_options=options,
    )
    job = session.scalar(
        select(Job).where(Job.id == job_id).with_for_update(), execution_options=options
    )
    return (run, job) if run and job else None


def _waiting_for(job_id) -> Any:
    """Subquery: unfinished dependencies of a job."""
    parent = select(Job.id, Job.status).subquery()
    return (
        select(JobDependency.id)
        .join(parent, parent.c.id == JobDependency.depends_on_job_id)
        .where(JobDependency.job_id == job_id, parent.c.status != "completed")
    )


def start_run(
    session: Session, pipeline_key: str, source: Source, params: dict[str, Any] | None = None
) -> WorkflowRun:
    """Create a run and its job graph. The same input and params return the existing run."""
    pipeline = registry.pipelines[pipeline_key]
    params = params or {}
    run_key = _hash(pipeline.key, pipeline.version, source.original_asset_id, params)
    existing = session.scalar(
        select(WorkflowRun).where(
            WorkflowRun.org_id == source.org_id, WorkflowRun.idempotency_key == run_key
        )
    )
    if existing:
        return existing
    run = WorkflowRun(
        id=uuid.uuid4(),
        org_id=source.org_id,
        project_id=source.project_id,
        source_id=source.id,
        pipeline_key=pipeline.key,
        pipeline_version=pipeline.version,
        plan={"steps": [{"key": s.key, "depends_on": s.depends_on} for s in pipeline.steps]},
        idempotency_key=run_key,
        status="pending",
    )
    session.add(run)
    session.flush()
    jobs: dict[str, Job] = {}
    created = _now()
    for position, step in enumerate(pipeline.steps):
        jobs[step.key] = job = Job(
            id=uuid.uuid4(),
            org_id=source.org_id,
            run_id=run.id,
            project_id=source.project_id,
            source_id=source.id,
            worker_type=step.key,
            queue=step.queue,
            max_retries=step.max_retries,
            idempotency_key=_hash(run_key, step.key),
            params=params,
            status="pending",
            progress=0,
            # Slightly apart, so that lists show the steps in their real order.
            created_at=created + timedelta(milliseconds=position),
        )
        session.add(job)
    session.flush()
    for step in pipeline.steps:
        for parent in step.depends_on:
            session.add(
                JobDependency(
                    org_id=source.org_id,
                    job_id=jobs[step.key].id,
                    depends_on_job_id=jobs[parent].id,
                )
            )
        if not step.depends_on:
            _enqueue(session, jobs[step.key])
        _notify_job(session, jobs[step.key])
    return run


def claim(session: Session, job_id: uuid.UUID, worker_name: str) -> Job | None:
    """Take a pending job. Returns None for duplicates, paused queues and unmet dependencies."""
    locked = _lock(session, job_id)
    if not locked:
        return None
    run, job = locked
    if job.status != "pending" or session.scalar(_waiting_for(job.id).limit(1)):
        return None
    if session.scalar(select(QueueControl.paused).where(QueueControl.queue == job.queue)):
        return None
    now = _now()
    job.status = "processing"
    job.progress = 0
    job.attempt_no += 1
    job.worker_name = worker_name
    job.error_code = job.error_message = None
    job.started_at = job.heartbeat_at = now
    job.finished_at = None
    session.add(
        JobAttempt(
            org_id=job.org_id, job_id=job.id, attempt_no=job.attempt_no, worker_name=worker_name
        )
    )
    _refresh_run(session, run)
    _notify_job(session, job)
    return job


def beat(session: Session, job_id: uuid.UUID, attempt_no: int, progress: int | None = None) -> bool:
    """Record that a worker is alive. False means the claim is gone and work must stop."""
    values: dict[str, Any] = {"heartbeat_at": _now()}
    if progress is not None:
        values["progress"] = max(0, min(99, progress))
    job = session.scalar(
        update(Job)
        .where(Job.id == job_id, Job.attempt_no == attempt_no, Job.status == "processing")
        .values(**values)
        .returning(Job)
        .execution_options(synchronize_session=False, populate_existing=True)
    )
    if job and progress is not None:
        _notify_job(session, job)
    return job is not None


def _owned(session: Session, job_id: uuid.UUID, attempt_no: int) -> tuple[WorkflowRun, Job] | None:
    locked = _lock(session, job_id)
    if not locked or locked[1].status != "processing" or locked[1].attempt_no != attempt_no:
        return None
    return locked


def _close_attempt(
    session: Session, job: Job, outcome: str, code: str | None = None, log: str | None = None
) -> None:
    attempt = session.scalar(
        select(JobAttempt).where(
            JobAttempt.job_id == job.id, JobAttempt.attempt_no == job.attempt_no
        )
    )
    if attempt:
        attempt.outcome = outcome
        attempt.error_code = code
        attempt.error_log = log[-20000:] if log else None
        if job.started_at:
            attempt.duration_ms = int((_now() - job.started_at).total_seconds() * 1000)


def complete(
    session: Session,
    job_id: uuid.UUID,
    attempt_no: int,
    result: dict[str, Any],
    model_used: str | None = None,
    apply: Callable[[Session, Job], None] | None = None,
) -> bool:
    """Finish a job and release the steps that waited for it. False if the claim was lost."""
    locked = _owned(session, job_id, attempt_no)
    if not locked:
        return False
    run, job = locked
    if apply:
        apply(session, job)
    job.status = "completed"
    job.progress = 100
    job.result = result
    job.model_used = model_used
    job.finished_at = _now()
    _close_attempt(session, job, "completed")
    session.flush()
    children = session.scalars(
        select(Job)
        .join(JobDependency, JobDependency.job_id == Job.id)
        .where(JobDependency.depends_on_job_id == job.id, Job.status == "pending")
    ).all()
    for child in children:
        if not session.scalar(_waiting_for(child.id).limit(1)):
            _enqueue(session, child)
    _refresh_run(session, run)
    _notify_job(session, job)
    return True


def _descendants(session: Session, job_id: uuid.UUID) -> list[Job]:
    tree = (
        select(JobDependency.job_id)
        .where(JobDependency.depends_on_job_id == job_id)
        .cte("tree", recursive=True)
    )
    tree = tree.union(
        select(JobDependency.job_id).join(tree, JobDependency.depends_on_job_id == tree.c.job_id)
    )
    return list(session.scalars(select(Job).where(Job.id.in_(select(tree.c.job_id)))))


def _cancel_job(session: Session, job: Job) -> None:
    if job.status == "processing":
        _close_attempt(session, job, "cancelled")
    job.status = "cancelled"
    job.finished_at = _now()
    _notify_job(session, job)


def fail(
    session: Session,
    job_id: uuid.UUID,
    attempt_no: int,
    code: str,
    message: str,
    log: str | None = None,
    *,
    retry: bool = True,
    review: bool = False,
) -> bool:
    """Record a failure. Temporary ones go back to the queue with a growing delay."""
    locked = _owned(session, job_id, attempt_no)
    if not locked:
        return False
    run, job = locked
    job.error_code, job.error_message = code, message
    _close_attempt(session, job, "needs_review" if review else "failed", code, log or message)
    if retry and not review and job.retry_count < job.max_retries:
        job.retry_count += 1
        job.status = "pending"
        job.progress = 0
        _enqueue(session, job, get_settings().job_retry_base_seconds * 3 ** (job.retry_count - 1))
    else:
        job.status = "needs_review" if review else "failed"
        job.finished_at = _now()
        if not review:
            for child in _descendants(session, job.id):
                if child.status == "pending":
                    _cancel_job(session, child)
    _refresh_run(session, run)
    _notify_job(session, job)
    return True


def retry_job(session: Session, job_id: uuid.UUID) -> bool:
    """Restart a stopped job, and the steps that were cancelled because of it."""
    locked = _lock(session, job_id)
    if not locked or locked[1].status not in RETRYABLE:
        return False
    run, job = locked
    for item in [job, *(c for c in _descendants(session, job.id) if c.status == "cancelled")]:
        item.status = "pending"
        item.progress = item.retry_count = 0
        item.error_code = item.error_message = None
        item.finished_at = item.queued_at = None
        _notify_job(session, item)
    session.flush()
    if not session.scalar(_waiting_for(job.id).limit(1)):
        _enqueue(session, job)
    _refresh_run(session, run)
    return True


def cancel_job(session: Session, job_id: uuid.UUID) -> bool:
    locked = _lock(session, job_id)
    if not locked or locked[1].status not in ACTIVE:
        return False
    run, job = locked
    _cancel_job(session, job)
    for child in _descendants(session, job.id):
        if child.status == "pending":
            _cancel_job(session, child)
    _refresh_run(session, run)
    return True


def cancel_run(session: Session, run_id: uuid.UUID) -> bool:
    run = session.scalar(
        select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update(),
        execution_options={"populate_existing": True},
    )
    if not run or run.status not in (*ACTIVE, "needs_review"):
        return False
    jobs = session.scalars(
        select(Job)
        .where(Job.run_id == run_id, Job.status.in_((*ACTIVE, "needs_review")))
        .with_for_update(),
        execution_options={"populate_existing": True},
    )
    for job in jobs:
        _cancel_job(session, job)
    _refresh_run(session, run)
    return True


# Dispatcher


def dispatch_ready(session: Session, send: Callable[[str, str], None], limit: int = 100) -> int:
    """Send due messages to Celery. A crash before commit only causes a harmless duplicate."""
    events = session.scalars(
        select(OutboxEvent)
        .where(OutboxEvent.dispatched_at.is_(None), OutboxEvent.available_at <= _now())
        .order_by(OutboxEvent.available_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    paused = set(session.scalars(select(QueueControl.queue).where(QueueControl.paused)))
    for item in events:
        job = session.get(Job, uuid.UUID(item.payload["job_id"]))
        # Paused jobs stay pending. Resuming the queue sends them again.
        if job and job.status == "pending" and job.queue not in paused:
            send(job.queue, str(job.id))
            job.queued_at = _now()
        item.dispatched_at = _now()
    return len(events)


def requeue_pending(
    session: Session, queue: str | None = None, waiting_seconds: float | None = None
) -> int:
    """Send runnable jobs again after a queue resumes or when a message was lost."""
    query = select(Job).where(Job.status == "pending", ~_waiting_for(Job.id).exists())
    if queue:
        query = query.where(Job.queue == queue)
    else:
        if waiting_seconds is None:
            waiting_seconds = get_settings().job_requeue_seconds
        query = query.where(
            Job.queued_at < _now() - timedelta(seconds=waiting_seconds),
            Job.queue.not_in(select(QueueControl.queue).where(QueueControl.paused)),
        )
    jobs = session.scalars(query.with_for_update(skip_locked=True)).all()
    for job in jobs:
        _enqueue(session, job)
    return len(jobs)


def recover_stale(session: Session) -> int:
    """Return jobs to the queue when their worker stopped sending heartbeats."""
    cutoff = _now() - timedelta(seconds=get_settings().job_stale_seconds)
    stale = session.execute(
        select(Job.id, Job.attempt_no).where(Job.status == "processing", Job.heartbeat_at < cutoff)
    ).all()
    count = 0
    for job_id, attempt_no in stale:
        locked = _owned(session, job_id, attempt_no)
        if locked and locked[1].heartbeat_at < cutoff:
            count += fail(
                session, job_id, attempt_no, "worker_lost", "The worker stopped before finishing."
            )
        session.commit()
    return count


def queue_counts(session: Session) -> dict[str, dict[str, int]]:
    rows = session.execute(
        select(Job.queue, Job.status, func.count())
        .where(Job.status.in_(ACTIVE))
        .group_by(Job.queue, Job.status)
    )
    counts: dict[str, dict[str, int]] = {}
    for queue, status, count in rows:
        counts.setdefault(queue, {})[status] = count
    return counts
