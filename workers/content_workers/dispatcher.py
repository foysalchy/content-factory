"""Moves ready jobs to Celery and repairs what a crash left behind."""

import logging
import signal
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial

import content_pipelines  # noqa: F401  registers the pipelines
from content_core import workflow
from content_core.db import owner_session
from content_core.models import OutboxEvent, Upload, UserSession, WorkerNode
from content_core.settings import get_settings
from content_core.storage import get_storage
from sqlalchemy import delete, select

from .celery_app import send_job

log = logging.getLogger("dispatcher")


def dispatch() -> None:
    with owner_session() as session:
        while workflow.dispatch_ready(session, send_job):
            session.commit()


def recover(waiting_seconds: float | None = None) -> None:
    with owner_session() as session:
        lost = workflow.recover_stale(session)
        resent = workflow.requeue_pending(session, waiting_seconds=waiting_seconds)
        session.commit()
    if lost or resent:
        log.info("recovered %s jobs from lost workers, sent %s again", lost, resent)


def clean() -> None:
    """Remove finished messages, old sessions and uploads nobody came back to."""
    now = datetime.now(UTC)
    with owner_session() as session:
        session.execute(
            delete(OutboxEvent).where(OutboxEvent.dispatched_at < now - timedelta(days=2))
        )
        session.execute(delete(UserSession).where(UserSession.expires_at < now))
        session.execute(delete(WorkerNode).where(WorkerNode.last_seen_at < now - timedelta(days=1)))
        session.commit()
        cutoff = now - timedelta(days=get_settings().upload_expire_days)
        old = session.scalars(
            select(Upload)
            .where(Upload.status == "uploading", Upload.updated_at < cutoff)
            .with_for_update(skip_locked=True)
        ).all()
        for upload in old:
            get_storage().abort_upload(upload.storage_key, upload.storage_upload_id)
            upload.status = "aborted"
        session.commit()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    # Redis may have restarted with the computer and lost its messages. Sending a job twice is
    # harmless, because only one worker can claim it.
    first_check: Callable[[], None] | None = partial(recover, 0)
    tasks: list[tuple[Callable[[], None], float]] = [
        (dispatch, get_settings().dispatcher_poll_seconds),
        (recover, 10),
        (clean, 3600),
    ]
    due = dict.fromkeys(range(len(tasks)), 0.0)
    log.info("dispatcher started")
    while not stop.is_set():
        if first_check:
            try:
                first_check()
                first_check = None
            except Exception:
                log.exception("first check failed, trying again")
        for i, (task, every) in enumerate(tasks):
            if time.monotonic() >= due[i]:
                try:
                    task()
                except Exception:
                    log.exception("%s failed, trying again", task.__name__)
                due[i] = time.monotonic() + every
        stop.wait(get_settings().dispatcher_poll_seconds)


if __name__ == "__main__":
    main()
