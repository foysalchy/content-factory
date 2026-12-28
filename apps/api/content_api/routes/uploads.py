import math
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import PurePath

import content_pipelines  # noqa: F401  registers the ingest pipeline
from botocore.exceptions import ClientError
from content_core.db import notify
from content_core.models import MediaAsset, Project, Season, Source, Upload, UploadPart
from content_core.rights import effective_rights, rights_problem
from content_core.settings import GIB, MIB, get_settings
from content_core.storage import get_storage, is_missing
from content_core.workflow import start_run
from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..common import get_or_404
from ..errors import ApiError
from ..schemas import (
    DiskOut,
    PartIn,
    PartOut,
    SignIn,
    SignOut,
    UploadIn,
    UploadOut,
    UploadState,
)
from ..security import Actor, Db, Editor

router = APIRouter(tags=["library"])

VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
}
MAX_PARTS = 10_000


def disk_space() -> DiskOut | None:
    settings = get_settings()
    if not settings.storage_data_path:
        return None
    try:
        usage = shutil.disk_usage(settings.storage_data_path)
    except OSError:
        return None
    return DiskOut(
        free_bytes=usage.free,
        total_bytes=usage.total,
        low=usage.free < 4 * settings.disk_reserve_bytes,
    )


def _state(session: Session, upload: Upload) -> UploadState:
    """Trust the storage server about what arrived, not only what the browser reported."""
    parts: list[PartOut] = []
    if upload.status == "uploading":
        stored = _stored_parts(upload)
        rows = session.scalars(
            select(UploadPart).where(UploadPart.upload_id == upload.id).order_by(UploadPart.part_no)
        )
        parts = [PartOut(part_no=r.part_no, sha256=r.sha256) for r in rows if r.part_no in stored]
    return UploadState(**UploadOut.model_validate(upload).model_dump(), parts=parts)


def _part_size(upload: Upload, part_no: int) -> int:
    if part_no < upload.part_count:
        return upload.part_bytes
    return upload.bytes - upload.part_bytes * (upload.part_count - 1)


def _stored_parts(upload: Upload) -> dict:
    try:
        parts = get_storage().list_parts(upload.storage_key, upload.storage_upload_id)
    except ClientError as exc:
        if is_missing(exc):
            return {}
        raise
    return {
        n: p
        for n, p in parts.items()
        if 1 <= n <= upload.part_count and p["Size"] == _part_size(upload, n)
    }


@router.get("/projects/{project_id}/uploads")
def unfinished_uploads(project_id: uuid.UUID, _actor: Editor, session: Db) -> list[UploadOut]:
    rows = session.scalars(
        select(Upload)
        .where(Upload.project_id == project_id, Upload.status == "uploading")
        .order_by(Upload.created_at)
    )
    return [UploadOut.model_validate(row) for row in rows]


@router.post("/projects/{project_id}/uploads", status_code=201)
def create_upload(project_id: uuid.UUID, body: UploadIn, actor: Editor, session: Db) -> UploadState:
    """Start an upload, or continue the unfinished upload of the same file."""
    settings, storage = get_settings(), get_storage()
    project = get_or_404(session, Project, project_id, "The project", lock=True)
    if project.status != "active":
        raise ApiError(409, "project_archived", "Restore this project before adding videos.")
    if project.kind == "anime":
        if body.season_id is None or body.episode_no is None:
            raise ApiError(422, "episode_required", "Choose the season and episode number.")
        season = get_or_404(session, Season, body.season_id, "The season")
        if season.project_id != project_id:
            raise ApiError(409, "wrong_project", "This season belongs to another project.")
    elif body.season_id or body.episode_no is not None:
        raise ApiError(422, "not_an_anime", "Only anime projects have seasons.")

    problem = rights_problem(effective_rights(session, project_id, body.season_id), "process")
    if problem:
        raise ApiError(403, *problem)

    name = PurePath(body.filename.replace("\\", "/")).name
    suffix = PurePath(name).suffix.lower()
    if suffix not in VIDEO_TYPES:
        raise ApiError(415, "unsupported_file", "Use an MP4, MKV or MOV file.")
    if body.bytes > settings.max_upload_bytes:
        limit = settings.max_upload_bytes / GIB
        raise ApiError(413, "file_too_large", f"The largest allowed file is {limit:g} GB.")

    fingerprint = f"{name}:{body.bytes}:{body.last_modified}"
    active = session.scalars(
        select(Upload).where(Upload.project_id == project_id, Upload.status == "uploading")
    ).all()
    for upload in active:
        same_place = (upload.season_id, upload.episode_no) == (body.season_id, body.episode_no)
        if same_place and upload.fingerprint == fingerprint:
            return _state(session, upload)
        if same_place and body.season_id:
            raise ApiError(
                409,
                "episode_uploading",
                "Another file is already uploading for this episode. Finish or cancel it first.",
            )
    if body.season_id and session.scalar(
        select(Source.id).where(
            Source.season_id == body.season_id, Source.episode_no == body.episode_no
        )
    ):
        raise ApiError(409, "episode_exists", "This episode already has a video.")

    disk = disk_space()
    if disk and disk.free_bytes < body.bytes + settings.disk_reserve_bytes:
        raise ApiError(
            507,
            "disk_full",
            "There is not enough free space on the storage drive for this video.",
            free_bytes=disk.free_bytes,
        )

    part_bytes = max(settings.upload_part_bytes, math.ceil(body.bytes / MAX_PARTS / MIB) * MIB)
    asset_id = uuid.uuid4()
    key = f"{actor.org.id}/originals/{asset_id}{suffix}"
    upload = Upload(
        id=asset_id,
        org_id=actor.org.id,
        project_id=project_id,
        season_id=body.season_id,
        episode_no=body.episode_no,
        title=body.title,
        language=body.language or project.source_language,
        filename=name,
        mime=VIDEO_TYPES[suffix],
        bytes=body.bytes,
        fingerprint=fingerprint,
        part_bytes=part_bytes,
        part_count=math.ceil(body.bytes / part_bytes),
        storage_key=key,
        storage_upload_id=storage.start_upload(key, VIDEO_TYPES[suffix]),
        status="uploading",
        created_by=actor.user.id,
    )
    session.add(upload)
    session.commit()
    return _state(session, upload)


def _active(session: Session, upload_id: uuid.UUID, *, lock: bool = False) -> Upload:
    upload = get_or_404(session, Upload, upload_id, "The upload", lock=lock)
    if upload.status != "uploading":
        raise ApiError(409, "upload_closed", f"This upload is already {upload.status}.")
    return upload


@router.get("/uploads/{upload_id}")
def get_upload(upload_id: uuid.UUID, _actor: Editor, session: Db) -> UploadState:
    return _state(session, get_or_404(session, Upload, upload_id, "The upload"))


@router.post("/uploads/{upload_id}/sign")
def sign_parts(upload_id: uuid.UUID, body: SignIn, _actor: Editor, session: Db) -> SignOut:
    upload = _active(session, upload_id)
    if any(not 1 <= n <= upload.part_count for n in body.part_numbers):
        raise ApiError(422, "invalid_part", "A part number is outside this upload.")
    storage = get_storage()
    return SignOut(
        urls={
            n: storage.part_url(upload.storage_key, upload.storage_upload_id, n)
            for n in body.part_numbers
        }
    )


@router.put("/uploads/{upload_id}/parts/{part_no}", status_code=204)
def record_part(
    upload_id: uuid.UUID, part_no: int, body: PartIn, actor: Editor, session: Db
) -> None:
    upload = _active(session, upload_id)
    if not 1 <= part_no <= upload.part_count:
        raise ApiError(422, "invalid_part", "The part number is outside this upload.")
    session.execute(
        insert(UploadPart)
        .values(
            id=uuid.uuid4(),
            org_id=actor.org.id,
            upload_id=upload_id,
            part_no=part_no,
            sha256=body.sha256,
        )
        .on_conflict_do_update(
            index_elements=["upload_id", "part_no"], set_={"sha256": body.sha256}
        )
    )
    # Keeps the upload from being cleaned up as abandoned.
    upload.updated_at = datetime.now(UTC)
    session.commit()


@router.post("/uploads/{upload_id}/complete")
def complete_upload(upload_id: uuid.UUID, actor: Editor, session: Db) -> dict[str, uuid.UUID]:
    """Join the parts, create the video and start its checks. Safe to call again."""
    storage = get_storage()
    upload = get_or_404(session, Upload, upload_id, "The upload", lock=True)
    if upload.status == "completed" and upload.source_id:
        return {"source_id": upload.source_id}
    if upload.status != "uploading":
        raise ApiError(409, "upload_closed", f"This upload is already {upload.status}.")
    problem = rights_problem(
        effective_rights(session, upload.project_id, upload.season_id), "process"
    )
    if problem:
        raise ApiError(403, *problem)

    # An earlier call may have joined the parts and then lost its connection.
    if storage.size(upload.storage_key) != upload.bytes:
        parts = _stored_parts(upload)
        missing = [n for n in range(1, upload.part_count + 1) if n not in parts]
        if missing:
            raise ApiError(
                409,
                "parts_missing",
                f"{len(missing)} parts of this file have not arrived yet.",
                missing=missing[:100],
            )
        storage.finish_upload(upload.storage_key, upload.storage_upload_id, parts)

    source = _create_source(session, actor, upload)
    session.commit()
    return {"source_id": source.id}


def _create_source(session: Session, actor: Actor, upload: Upload) -> Source:
    asset = MediaAsset(
        id=uuid.uuid4(),
        org_id=actor.org.id,
        kind="original",
        storage_key=upload.storage_key,
        filename=upload.filename,
        mime=upload.mime,
        bytes=upload.bytes,
    )
    session.add(asset)
    session.flush()
    source = Source(
        id=uuid.uuid4(),
        org_id=actor.org.id,
        project_id=upload.project_id,
        season_id=upload.season_id,
        episode_no=upload.episode_no,
        title=upload.title,
        original_asset_id=asset.id,
        language=upload.language,
        status="processing",
    )
    session.add(source)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ApiError(409, "episode_exists", "This episode already has a video.") from exc
    upload.status, upload.source_id = "completed", source.id
    start_run(session, "ingest", source)
    notify(session, actor.org.id, type="source", project_id=source.project_id, source_id=source.id)
    return source


@router.delete("/uploads/{upload_id}", status_code=204)
def cancel_upload(upload_id: uuid.UUID, _actor: Editor, session: Db) -> None:
    upload = _active(session, upload_id, lock=True)
    get_storage().abort_upload(upload.storage_key, upload.storage_upload_id)
    # Covers a file that was joined but never became a video.
    get_storage().delete(upload.storage_key)
    upload.status = "aborted"
    session.commit()
