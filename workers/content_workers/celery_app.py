from celery import Celery
from content_core.settings import get_settings
from kombu import Queue

RUN_JOB = "content_factory.run_job"
# Queues from the design. A worker chooses which of them to serve.
QUEUES = ("media", "render", "gpu", "brain", "publish")

app = Celery("content_factory", broker=get_settings().redis_url)
app.conf.update(
    # Results and recovery live in PostgreSQL, so Celery only carries the job id.
    task_ignore_result=True,
    task_acks_late=False,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_queues=[Queue(name) for name in QUEUES],
    task_default_queue="media",
    worker_hijack_root_logger=False,
)


def send_job(queue: str, job_id: str) -> None:
    app.send_task(RUN_JOB, args=[job_id], queue=queue)
