"""Tests run against real PostgreSQL, Redis and S3 storage, so nothing here is mocked."""

import hashlib
import os
import subprocess
import uuid

import psycopg
import pytest

HOST = os.environ.get("TEST_HOST", "localhost")
OWNER = os.environ.get("TEST_OWNER", "cf_owner:cf_owner")
DB = "content_factory_test"
os.environ.update(
    OWNER_DATABASE_URL=f"postgresql+psycopg://{OWNER}@{HOST}:5432/{DB}",
    DATABASE_URL=f"postgresql+psycopg://cf_app:cf_app@{HOST}:5432/{DB}",
    REDIS_URL=f"redis://{HOST}:6379/9",
    S3_BUCKET="content-factory-test",
    ALLOW_REGISTRATION="true",
    # The smallest part size S3 accepts, so small test files still use several parts.
    UPLOAD_PART_BYTES=str(5 * 1024 * 1024),
    JOB_RETRY_BASE_SECONDS="0",
)

import httpx  # noqa: E402
from content_api.main import app  # noqa: E402
from content_core import bootstrap, workflow  # noqa: E402
from content_core.db import owner_session, redis_client  # noqa: E402
from content_workers.runner import run_job  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RIGHTS = {"ownership_status": "owned", "publishing_allowed": True, "confirmed": True}
API = "/api/v1"


@pytest.fixture(scope="session", autouse=True)
def database():
    with psycopg.connect(f"postgresql://{OWNER}@{HOST}:5432/postgres", autocommit=True) as conn:
        conn.execute(f"drop database if exists {DB} with (force)")
        conn.execute(f"create database {DB}")
    bootstrap.main()
    redis_client().flushdb()


class Client(TestClient):
    """A signed-in user of a new organization."""

    def __init__(self):
        super().__init__(app, base_url="http://localhost:3000")
        self.email = f"{uuid.uuid4().hex[:12]}@example.com"

    def call(self, method: str, path: str, expect: int = 200, **kwargs):
        res = self.request(method, API + path, **kwargs)
        assert res.status_code == expect, res.text
        return res.json() if res.content else None

    def project(self, kind: str = "movie", rights: bool = True) -> dict:
        made = self.call("POST", "/projects", 201, json={"name": "Test title", "kind": kind})
        if rights:
            self.call("PUT", f"/projects/{made['id']}/rights", json=RIGHTS)
        return self.call("GET", f"/projects/{made['id']}")

    def start(self, project: dict, data: bytes, name: str = "movie.mp4", expect=201, **extra):
        body = {"filename": name, "bytes": len(data), "title": name, "last_modified": 1, **extra}
        return self.call("POST", f"/projects/{project['id']}/uploads", expect, json=body)

    def send_part(self, upload: dict, data: bytes, part_no: int, sha256: str | None = None):
        size = upload["part_bytes"]
        chunk = data[(part_no - 1) * size : part_no * size]
        path = f"/uploads/{upload['id']}"
        urls = self.call("POST", f"{path}/sign", json={"part_numbers": [part_no]})["urls"]
        httpx.put(urls[str(part_no)], content=chunk).raise_for_status()
        digest = sha256 or hashlib.sha256(chunk).hexdigest()
        self.call("PUT", f"{path}/parts/{part_no}", 204, json={"sha256": digest})

    def upload(self, project: dict, data: bytes, **extra) -> str:
        upload = self.start(project, data, **extra)
        for part_no in range(1, upload["part_count"] + 1):
            self.send_part(upload, data, part_no)
        return self.call("POST", f"/uploads/{upload['id']}/complete")["source_id"]

    def jobs(self, source_id: str) -> dict[str, dict]:
        runs = self.call("GET", f"/sources/{source_id}/runs")
        return {job["worker_type"]: job for job in runs[0]["jobs"]}


@pytest.fixture
def new_client():
    def make() -> Client:
        client = Client()
        body = {
            "email": client.email,
            "name": "Tester",
            "password": "correct-horse-battery",
            "organization": "Test org",
        }
        client.call("POST", "/auth/register", 201, json=body)
        return client

    return make


@pytest.fixture
def client(new_client) -> Client:
    return new_client()


def dispatch() -> list[str]:
    sent: list[str] = []
    with owner_session() as session:
        workflow.dispatch_ready(session, lambda _queue, job_id: sent.append(job_id))
        session.commit()
    return sent


@pytest.fixture
def work():
    """Do what the dispatcher and worker do, until nothing is waiting."""

    def drain() -> None:
        while sent := dispatch():
            for job_id in sent:
                run_job(uuid.UUID(job_id), "test-worker")

    drain()
    return drain


@pytest.fixture(scope="session")
def video(tmp_path_factory) -> bytes:
    """A real 12 second video with Japanese audio, larger than two upload parts."""
    path = tmp_path_factory.mktemp("video") / "test.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24:d=12"]
        + ["-f", "lavfi", "-i", "sine=440:d=12", "-c:v", "libx264", "-preset", "ultrafast"]
        + ["-b:v", "8M", "-minrate", "8M", "-maxrate", "8M", "-bufsize", "8M"]
        + ["-x264-params", "nal-hrd=cbr", "-pix_fmt", "yuv420p", "-c:a", "aac"]
        + ["-metadata:s:a:0", "language=jpn", "-shortest", str(path)],
        check=True,
    )
    data = path.read_bytes()
    assert len(data) > 10 * 1024 * 1024
    return data
