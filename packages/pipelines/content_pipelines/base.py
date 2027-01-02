import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from content_core.models import Job
from content_core.storage import Storage
from sqlalchemy.orm import Session


class StepError(Exception):
    """A failure the user can understand. Not retried unless `retry` is set."""

    def __init__(self, code: str, message: str, *, retry: bool = False, log: str | None = None):
        super().__init__(message)
        self.code, self.message, self.retry, self.log = code, message, retry, log


class NeedsReview(Exception):
    """The step finished but a person must decide what happens next."""


class JobStopped(Exception):
    """The job was cancelled or given to another worker."""


@dataclass
class StepContext:
    job_id: uuid.UUID
    org_id: uuid.UUID
    source_id: uuid.UUID
    params: dict[str, Any]
    storage: Storage
    workdir: Path
    progress: Callable[[float], None]
    # Opens a short read session. Never hold it during long work.
    session: Callable[[], Any]
    check: Callable[[], None]


@dataclass
class StepResult:
    result: dict[str, Any] = field(default_factory=dict)
    model_used: str | None = None
    # Saves domain data in the same transaction that completes the job.
    apply: Callable[[Session, Job], None] | None = None


Step = Callable[[StepContext], StepResult]
