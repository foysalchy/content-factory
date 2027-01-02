import hashlib
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import RIGHTS
from content_core.db import owner_session
from content_core.models import MediaAsset, SourceRights
from content_core.storage import get_storage
from sqlalchemy import select, update
from sqlalchemy.exc import DatabaseError

FIVE_MB = 5 * 1024 * 1024


def code(res: dict) -> str:
    return res["error"]["code"]


def test_no_upload_without_permission(client):
    project = client.project(rights=False)
    assert code(client.start(project, b"x", expect=403)) == "rights_not_confirmed"
    path = f"/projects/{project['id']}/rights"
    client.call("PUT", path, 422, json={**RIGHTS, "confirmed": False})
    client.call("PUT", path, 422, json={**RIGHTS, "ownership_status": "licensed"})
    state = client.call("PUT", path, json={**RIGHTS, "publishing_allowed": False})
    assert state["can_process"] and not state["can_publish"]
    client.start(project, b"x")


def test_expired_permission_blocks_upload(client):
    project = client.project()
    with owner_session() as session:
        past = datetime.now(UTC) - timedelta(days=1)
        session.execute(
            update(SourceRights)
            .where(SourceRights.project_id == project["id"])
            .values(expires_at=past)
        )
        session.commit()
    assert code(client.start(project, b"x", expect=403)) == "rights_expired"


def test_season_permission_overrides_project(client):
    project = client.project("anime")
    season = project["seasons"][0]["id"]
    override = {**RIGHTS, "publishing_allowed": False}
    state = client.call("PUT", f"/seasons/{season}/rights", json=override)
    assert state["scope"] == "season" and not state["can_publish"]
    client.call("DELETE", f"/seasons/{season}/rights", 204)
    again = client.call("GET", f"/projects/{project['id']}")["seasons"][0]["rights"]
    assert again["scope"] == "project" and again["can_publish"]


def test_upload_resumes_and_keeps_the_exact_file(client, video, work):
    project = client.project()
    upload = client.start(project, video)
    assert upload["part_count"] == 3
    client.send_part(upload, video, 1)
    client.send_part(upload, video, 3)
    missing = client.call("POST", f"/uploads/{upload['id']}/complete", 409)
    assert missing["error"]["details"]["missing"] == [2]

    again = client.start(project, video)
    assert again["id"] == upload["id"]
    assert [p["part_no"] for p in again["parts"]] == [1, 3]
    client.send_part(upload, video, 2)
    source_id = client.call("POST", f"/uploads/{upload['id']}/complete")["source_id"]
    # A repeated request, as after a lost connection, gives the same video.
    repeat = client.call("POST", f"/uploads/{upload['id']}/complete")
    assert repeat["source_id"] == source_id

    work()
    source = client.call("GET", f"/sources/{source_id}")
    assert source["status"] == "ready"
    assert source["sha256"] == hashlib.sha256(video).hexdigest()
    assert (source["width"], source["height"], source["fps"]) == (640, 360, 24)
    assert abs(source["duration_ms"] - 12_000) < 200
    assert source["language"] == "jpn"
    assert httpx.get(source["poster_url"]).content.startswith(b"\xff\xd8")
    url = client.call("GET", f"/sources/{source_id}/video")["url"]
    assert httpx.get(url).content == video
    part = httpx.get(url, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == video[100:200]


def test_damaged_part_is_found(client, video, work):
    project = client.project()
    upload = client.start(project, video)
    for part_no in (1, 2, 3):
        client.send_part(upload, video, part_no, sha256="0" * 64 if part_no == 2 else None)
    source_id = client.call("POST", f"/uploads/{upload['id']}/complete")["source_id"]
    work()
    jobs = client.jobs(source_id)
    assert jobs["verify_original"]["error_code"] == "hash_mismatch"
    assert jobs["verify_original"]["retry_count"] == 0
    assert jobs["probe_media"]["status"] == "cancelled"
    assert client.call("GET", f"/sources/{source_id}")["status"] == "failed"


def test_file_that_is_not_a_video(client, work):
    source_id = client.upload(client.project(), b"this is not a video")
    work()
    job = client.jobs(source_id)["probe_media"]
    assert (job["status"], job["error_code"]) == ("failed", "unsupported_media")
    log = client.call("GET", f"/jobs/{job['id']}")["attempts"][0]["error_log"]
    assert "X-Amz-" not in log


def test_verified_original_cannot_change(client, video, work):
    client.upload(client.project(), video)
    work()
    with owner_session() as session:
        asset = session.scalar(select(MediaAsset).where(MediaAsset.immutable).limit(1))
        asset.sha256 = "0" * 64
        with pytest.raises(DatabaseError, match="immutable"):
            session.flush()


def test_anime_episodes(client):
    project = client.project("anime")
    season = project["seasons"][0]["id"]
    assert code(client.start(project, b"x", expect=422)) == "episode_required"
    first = {"season_id": season, "episode_no": 1}
    client.start(project, b"x", **first)
    other = client.start(project, b"yy", name="other.mkv", expect=409, **first)
    assert code(other) == "episode_uploading"
    client.upload(project, b"x", **first)
    assert code(client.start(project, b"x", expect=409, **first)) == "episode_exists"
    client.call("POST", f"/projects/{project['id']}/seasons", 409, json={"number": 1})
    client.call("DELETE", f"/seasons/{season}", 409)
    client.call("DELETE", f"/projects/{project['id']}", 409)


def test_rejected_files(client):
    project = client.project()
    assert code(client.start(project, b"x", name="a.exe", expect=415)) == "unsupported_file"
    body = {"filename": "a.mp4", "title": "a", "bytes": 21 * 1024**3}
    res = client.call("POST", f"/projects/{project['id']}/uploads", 413, json=body)
    assert code(res) == "file_too_large"


def test_cancel_upload_frees_the_parts(client):
    project = client.project()
    upload = client.start(project, b"x" * 10)
    client.send_part(upload, b"x" * 10, 1)
    client.call("DELETE", f"/uploads/{upload['id']}", 204)
    client.call("POST", f"/uploads/{upload['id']}/complete", 409)
    assert client.call("GET", f"/projects/{project['id']}/uploads") == []


def test_only_owner_deletes_a_video_and_files_go_too(client, video, work):
    source_id = client.upload(client.project(), video)
    client.call("DELETE", f"/sources/{source_id}", 409)
    work()
    with owner_session() as session:
        sha = hashlib.sha256(video).hexdigest()
        keys = session.scalars(
            select(MediaAsset.storage_key)
            .where(MediaAsset.sha256 == sha)
            .order_by(MediaAsset.created_at.desc())
            .limit(1)
        ).all()
    client.call("DELETE", f"/sources/{source_id}", 204)
    client.call("GET", f"/sources/{source_id}", 404)
    assert [get_storage().size(key) for key in keys] == [None]


def test_permission_document(client):
    files = {"file": ("license.pdf", b"%PDF-1.4 test", "application/pdf")}
    asset = client.call("POST", "/evidence", 201, files=files)
    project = client.project(rights=False)
    body = {**RIGHTS, "evidence_asset_id": asset["id"]}
    client.call("PUT", f"/projects/{project['id']}/rights", json=body)
    url = client.call("GET", f"/assets/{asset['id']}/url")["url"]
    assert httpx.get(url).content == b"%PDF-1.4 test"
    bad = {"file": ("page.html", b"<script>", "text/html")}
    client.call("POST", "/evidence", 415, files=bad)


def test_library_search_and_pages(client):
    project = client.project()
    for name in ("alpha.mp4", "beta.mp4", "100%.mp4"):
        client.upload(project, name.encode(), name=name)
    found = client.call("GET", "/sources", params={"q": "%"})["items"]
    assert [s["title"] for s in found] == ["100%.mp4"]
    page = client.call("GET", "/sources", params={"limit": 2})
    rest = client.call("GET", "/sources", params={"limit": 2, "cursor": page["next_cursor"]})
    assert [s["title"] for s in page["items"] + rest["items"]] == [
        "100%.mp4",
        "beta.mp4",
        "alpha.mp4",
    ]
    assert rest["next_cursor"] is None
