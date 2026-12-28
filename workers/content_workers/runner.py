"""Runs one job: claim it, keep its heartbeat going, and save the outcome."""

import logging
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path

from content_core import workflow
from content_core.db import owner_session
from content_core.settings import get_settings
from content_core.storage import get_storage
from content_pipelines import STEPS
from content_pipelines.base import JobStopped, NeedsReview, StepContext, StepError

log = logging.getLogger(__name__)


class Heartbeat:
    """Reports from a thread, so a long command cannot make a live job look dead."""

    def __init__(self, job_id: uuid.UUID, attempt_no: int):
        self.job_id, self.attempt_no = job_id, attempt_no
        self.lost = threading.Event()
        self._stop = threading.Event()
        self._progress: int | None = None
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def __enter__(self) -> "Heartbeat":
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._thread.join()

    def progress(self, value: float) -> None:
        self._progress = int(value)
        self.check()

    def check(self) -> None:
        if self.lost.is_set():
            raise JobStopped

    def _loop(self) -> None:
        sent, last = None, time.monotonic()
        # Progress goes out each second, plain heartbeats less often.
        while not self._stop.wait(1):
            progress = self._progress
            changed = progress != sent
            if not changed and time.monotonic() - last < get_settings().job_heartbeat_seconds:
                continue
            try:
                with owner_session() as session:
                    alive = workflow.beat(
                        session, self.job_id, self.attempt_no, progress if changed else None
                    )
                    session.commit()
            except Exception:
                log.warning("heartbeat failed", exc_info=True)
                continue
            sent, last = progress, time.monotonic()
            if not alive:
                self.lost.set()
                return


def run_job(job_id: uuid.UUID, worker_name: str) -> str | None:
    """Return the outcome, or None when there was nothing to do."""
    with owner_session() as session:
        job = workflow.claim(session, job_id, worker_name)
        session.commit()
    if not job:
        return None
    attempt = job.attempt_no
    log.info("job %s %s attempt %s started", job.id, job.worker_type, attempt)

    def failed(code: str, message: str, detail: str | None, **options) -> str:
        with owner_session() as session:
            workflow.fail(session, job_id, attempt, code, message, detail, **options)
            session.commit()
        log.warning("job %s %s: %s", job_id, code, message)
        return "failed"

    try:
        with (
            Heartbeat(job_id, attempt) as heart,
            tempfile.TemporaryDirectory(prefix="cf-job-") as workdir,
        ):
            step = STEPS.get(job.worker_type)
            if not step:
                raise StepError("unknown_step", f"This worker cannot run {job.worker_type}.")
            done = step(
                StepContext(
                    job_id=job.id,
                    org_id=job.org_id,
                    source_id=job.source_id,
                    params=job.params,
                    storage=get_storage(),
                    workdir=Path(workdir),
                    progress=heart.progress,
                    session=owner_session,
                    check=heart.check,
                )
            )
        with owner_session() as session:
            saved = workflow.complete(
                session, job_id, attempt, done.result, done.model_used, done.apply
            )
            session.commit()
        return "completed" if saved else "stopped"
    except JobStopped:
        log.info("job %s stopped", job_id)
        return "stopped"
    except NeedsReview as exc:
        return failed("needs_review", str(exc), None, review=True)
    except StepError as exc:
        return failed(exc.code, exc.message, exc.log, retry=exc.retry)
    except Exception as exc:
        return failed("internal_error", f"{type(exc).__name__}: {exc}", traceback.format_exc())
