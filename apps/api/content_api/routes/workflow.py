import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import redis.asyncio as aioredis
from content_core import workflow
from content_core.db import app_session, owner_session
from content_core.models import (
    Job,
    JobAttempt,
    MediaAsset,
    Project,
    QueueControl,
    Source,
    SourceRights,
    Upload,
    WorkerNode,
    WorkflowRun,
)
from content_core.settings import get_settings
from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert

from ..common import get_or_404, page
from ..errors import ApiError, not_found
from ..schemas import (
    AttemptOut,
    DashboardOut,
    JobDetail,
    JobListItem,
    JobOut,
    Page,
    QueueIn,
    QueueOut,
    RunOut,
    WorkerOut,
    WorkersOut,
)
from ..security import COOKIE, Db, Editor, PlatformAdmin, find_actor
from .sources import run_out
from .uploads import disk_space

router = APIRouter(tags=["workflow"])

WORKER_ONLINE = timedelta(seconds=30)
STREAM_SECONDS = 900


def _job_query():
    return (
        select(Job, Project.name, Source.title)
        .join(Project, Project.id == Job.project_id)
        .outerjoin(Source, Source.id == Job.source_id)
    )


def _job_fields(row) -> dict:
    job, project_name, source_title = row
    return {
        **JobOut.model_validate(job).model_dump(),
        "project_name": project_name,
        "source_title": source_title,
    }


@router.get("/jobs")
def list_jobs(
    session: Db,
    status: str | None = None,
    project_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> Page[JobListItem]:
    query = _job_query()
    if status:
        query = query.where(Job.status.in_(status.split(",")))
    if project_id:
        query = query.where(Job.project_id == project_id)
    rows, following = page(session, query, Job, cursor, limit)
    return Page(items=[JobListItem(**_job_fields(row)) for row in rows], next_cursor=following)


@router.get("/jobs/{job_id}")
def get_job(job_id: uuid.UUID, session: Db) -> JobDetail:
    row = session.execute(_job_query().where(Job.id == job_id)).first()
    if not row:
        raise not_found("The job")
    attempts = session.scalars(
        select(JobAttempt).where(JobAttempt.job_id == job_id).order_by(JobAttempt.attempt_no.desc())
    )
    return JobDetail(
        **_job_fields(row),
        result=row[0].result,
        attempts=[AttemptOut.model_validate(a) for a in attempts],
    )


@router.post("/jobs/{job_id}/retry", status_code=204)
def retry_job(job_id: uuid.UUID, _actor: Editor, session: Db) -> None:
    get_or_404(session, Job, job_id, "The job")
    if not workflow.retry_job(session, job_id):
        raise ApiError(409, "job_not_stopped", "Only a stopped job can be started again.")
    session.commit()


@router.post("/jobs/{job_id}/cancel", status_code=204)
def cancel_job(job_id: uuid.UUID, _actor: Editor, session: Db) -> None:
    get_or_404(session, Job, job_id, "The job")
    if not workflow.cancel_job(session, job_id):
        raise ApiError(409, "job_finished", "This job has already stopped.")
    session.commit()


@router.get("/runs/{run_id}")
def get_run(run_id: uuid.UUID, session: Db) -> RunOut:
    return run_out(session, get_or_404(session, WorkflowRun, run_id, "The run"))


@router.post("/runs/{run_id}/cancel", status_code=204)
def cancel_run(run_id: uuid.UUID, _actor: Editor, session: Db) -> None:
    get_or_404(session, WorkflowRun, run_id, "The run")
    if not workflow.cancel_run(session, run_id):
        raise ApiError(409, "run_finished", "This run has already stopped.")
    session.commit()


# Workers belong to the installation, not to one organization.


def _online(node: WorkerNode) -> bool:
    return datetime.now(UTC) - node.last_seen_at < WORKER_ONLINE


@router.get("/workers")
def list_workers(_actor: PlatformAdmin) -> WorkersOut:
    with owner_session() as session:
        nodes = session.scalars(select(WorkerNode).order_by(WorkerNode.name)).all()
        counts = workflow.queue_counts(session)
        paused = set(session.scalars(select(QueueControl.queue).where(QueueControl.paused)))
        running = dict(
            session.execute(
                select(Job.worker_name, func.count())
                .where(Job.status == "processing")
                .group_by(Job.worker_name)
            ).all()
        )
    return WorkersOut(
        queues=[
            QueueOut(
                name=name,
                paused=name in paused,
                pending=counts.get(name, {}).get("pending", 0),
                processing=counts.get(name, {}).get("processing", 0),
                workers_online=sum(_online(n) and name in n.queues for n in nodes),
            )
            for name in workflow.registry.queues
        ],
        workers=[
            WorkerOut(
                name=n.name,
                queues=n.queues,
                concurrency=n.concurrency,
                started_at=n.started_at,
                last_seen_at=n.last_seen_at,
                online=_online(n),
                running_jobs=running.get(n.name, 0),
            )
            for n in nodes
        ],
    )


@router.put("/queues/{queue}", status_code=204)
def set_queue(queue: str, body: QueueIn, _actor: PlatformAdmin) -> None:
    """A paused queue finishes its running jobs but starts no new ones."""
    if queue not in workflow.registry.queues:
        raise not_found("The queue")
    with owner_session() as session:
        session.execute(
            insert(QueueControl)
            .values(id=uuid.uuid4(), queue=queue, paused=body.paused)
            .on_conflict_do_update(index_elements=["queue"], set_={"paused": body.paused})
        )
        if not body.paused:
            workflow.requeue_pending(session, queue)
        session.commit()


@router.get("/dashboard")
def dashboard(session: Db) -> DashboardOut:
    videos, size = session.execute(
        select(func.count(), func.coalesce(func.sum(MediaAsset.bytes), 0)).where(
            MediaAsset.kind == "original"
        )
    ).one()
    has_rights = (
        select(SourceRights.id)
        .where(
            SourceRights.project_id == Project.id,
            SourceRights.season_id.is_(None),
            SourceRights.source_id.is_(None),
            or_(SourceRights.expires_at.is_(None), SourceRights.expires_at > func.now()),
        )
        .exists()
    )
    active = select(func.count()).select_from(Project).where(Project.status == "active")
    seen = session.scalar(select(func.max(WorkerNode.last_seen_at)))
    recent = datetime.now(UTC) - WORKER_ONLINE
    return DashboardOut(
        projects=session.scalar(active),
        videos=videos,
        video_bytes=int(size),
        jobs=dict(session.execute(select(Job.status, func.count()).group_by(Job.status)).all()),
        workers_online=session.scalar(
            select(func.count()).select_from(WorkerNode).where(WorkerNode.last_seen_at > recent)
        )
        if seen
        else 0,
        disk=disk_space(),
        projects_without_rights=session.scalar(active.where(~has_rights)),
        unfinished_uploads=session.scalar(
            select(func.count()).select_from(Upload).where(Upload.status == "uploading")
        ),
    )


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    """Live changes. The browser reconnects by itself when the stream ends."""

    def sign_in():
        # Own short session, so an open stream does not hold a database connection.
        with app_session() as session:
            return find_actor(session, request.cookies.get(COOKIE))

    actor = await run_in_threadpool(sign_in)
    if not actor:
        raise ApiError(401, "not_signed_in", "Please sign in.")

    async def stream():
        client = aioredis.Redis.from_url(get_settings().redis_url)
        try:
            async with client.pubsub() as pubsub:
                await pubsub.subscribe(f"org:{actor.org.id}")
                yield "retry: 2000\nevent: ready\ndata: {}\n\n"
                # Ends after a while so that a signed-out user stops receiving events.
                async with asyncio.timeout(STREAM_SECONDS):
                    while True:
                        message = await pubsub.get_message(
                            ignore_subscribe_messages=True, timeout=15
                        )
                        yield f"data: {message['data'].decode()}\n\n" if message else ": ping\n\n"
        except TimeoutError:
            return
        finally:
            await client.aclose()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
