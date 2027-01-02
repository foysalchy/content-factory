"""Celery worker: `celery -A content_workers.worker worker -Q media`."""

import logging
import threading
import uuid
from datetime import UTC, datetime

from celery.signals import worker_process_init, worker_ready, worker_shutdown
from content_core.db import app_engine, owner_engine, owner_session
from content_core.models import WorkerNode
from sqlalchemy.dialects.postgresql import insert

from .celery_app import RUN_JOB, app
from .runner import run_job

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(__name__)
_stop = threading.Event()

REPORT_SECONDS = 10


@app.task(name=RUN_JOB, bind=True)
def run_job_task(self, job_id: str) -> None:
    run_job(uuid.UUID(job_id), self.request.hostname)


@worker_process_init.connect
def _fresh_connections(**_kwargs) -> None:
    # Forked processes must not share database connections with the parent.
    for engine in (owner_engine, app_engine):
        if engine.cache_info().currsize:
            engine().dispose(close=False)


def _report(name: str, queues: list[str], concurrency: int) -> None:
    started = datetime.now(UTC)
    while True:
        values = {
            "queues": queues,
            "concurrency": concurrency,
            "started_at": started,
            "last_seen_at": datetime.now(UTC),
        }
        try:
            with owner_session() as session:
                session.execute(
                    insert(WorkerNode)
                    .values(id=uuid.uuid4(), name=name, **values)
                    .on_conflict_do_update(index_elements=["name"], set_=values)
                )
                session.commit()
        except Exception:
            log.warning("could not report worker status", exc_info=True)
        if _stop.wait(REPORT_SECONDS):
            return


@worker_ready.connect
def _start_reporting(sender, **_kwargs) -> None:
    queues = sorted(q.name for q in sender.task_consumer.queues)
    args = (sender.hostname, queues, sender.controller.concurrency)
    threading.Thread(target=_report, args=args, daemon=True).start()


@worker_shutdown.connect
def _stop_reporting(**_kwargs) -> None:
    _stop.set()
