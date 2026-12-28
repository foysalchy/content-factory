import uuid

from content_core.db import notify
from content_core.models import (
    Job,
    MediaAsset,
    Project,
    Season,
    Source,
    WorkflowRun,
)
from content_core.storage import get_storage
from content_core.workflow import ACTIVE
from fastapi import APIRouter, Query
from sqlalchemy import Select, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from ..common import audit, get_or_404, page
from ..errors import ApiError, not_found
from ..schemas import LibraryItem, Page, RunOut, SourceDetail, SourceOut, SourcePatch
from ..security import CurrentActor, Db, Editor, Owner

router = APIRouter(tags=["library"])

Poster = aliased(MediaAsset)


def source_query() -> Select:
    return (
        select(Source, MediaAsset, Poster)
        .join(MediaAsset, MediaAsset.id == Source.original_asset_id)
        .outerjoin(Poster, Poster.id == Source.poster_asset_id)
    )


def _fields(source: Source, original: MediaAsset, poster: MediaAsset | None) -> dict:
    names = SourceOut.model_fields.keys() - {"bytes", "filename", "poster_url"}
    return {
        **{name: getattr(source, name) for name in names},
        "bytes": original.bytes,
        "filename": original.filename,
        "poster_url": get_storage().url(poster.storage_key) if poster else None,
    }


def source_out(row) -> SourceOut:
    return SourceOut(**_fields(*row))


def _library_query() -> Select:
    return (
        source_query()
        .add_columns(Project, Season.number)
        .join(Project, Project.id == Source.project_id)
        .outerjoin(Season, Season.id == Source.season_id)
    )


def _library_fields(row) -> dict:
    source, original, poster, project, season_number = row
    return {
        **_fields(source, original, poster),
        "project_name": project.name,
        "project_kind": project.kind,
        "season_number": season_number,
    }


@router.get("/sources")
def list_sources(
    session: Db,
    q: str | None = None,
    status: str | None = None,
    kind: str | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> Page[LibraryItem]:
    query = _library_query()
    if q:
        query = query.where(
            or_(
                Source.title.icontains(q, autoescape=True),
                Project.name.icontains(q, autoescape=True),
                MediaAsset.filename.icontains(q, autoescape=True),
            )
        )
    if status:
        query = query.where(Source.status == status)
    if kind:
        query = query.where(Project.kind == kind)
    rows, following = page(session, query, Source, cursor, limit)
    return Page(items=[LibraryItem(**_library_fields(row)) for row in rows], next_cursor=following)


@router.get("/sources/{source_id}")
def get_source(source_id: uuid.UUID, session: Db) -> SourceDetail:
    from .projects import rights_state

    row = session.execute(_library_query().where(Source.id == source_id)).first()
    if not row:
        raise not_found("The video")
    source, original = row[0], row[1]
    return SourceDetail(
        **_library_fields(row),
        media_info=source.media_info,
        sha256=original.sha256,
        rights=rights_state(session, source.project_id, source.season_id, source.id),
    )


@router.get("/sources/{source_id}/video")
def get_video_url(source_id: uuid.UUID, _actor: CurrentActor, session: Db) -> dict[str, str]:
    source = get_or_404(session, Source, source_id, "The video")
    original = session.get_one(MediaAsset, source.original_asset_id)
    return {"url": get_storage().url(original.storage_key), "mime": original.mime}


@router.get("/sources/{source_id}/runs")
def get_runs(source_id: uuid.UUID, session: Db) -> list[RunOut]:
    get_or_404(session, Source, source_id, "The video")
    runs = session.scalars(
        select(WorkflowRun)
        .where(WorkflowRun.source_id == source_id)
        .order_by(WorkflowRun.created_at.desc())
    ).all()
    return [run_out(session, run) for run in runs]


def run_out(session, run: WorkflowRun) -> RunOut:
    order = {step["key"]: i for i, step in enumerate(run.plan["steps"])}
    jobs = session.scalars(select(Job).where(Job.run_id == run.id)).all()
    fields = {name: getattr(run, name) for name in RunOut.model_fields if name != "jobs"}
    return RunOut(**fields, jobs=sorted(jobs, key=lambda j: order.get(j.worker_type, 0)))


@router.patch("/sources/{source_id}", status_code=204)
def update_source(source_id: uuid.UUID, body: SourcePatch, actor: Editor, session: Db) -> None:
    source = get_or_404(session, Source, source_id, "The video")
    changes = body.model_dump(exclude_unset=True)
    if ("season_id" in changes or "episode_no" in changes) and source.season_id is None:
        raise ApiError(409, "not_an_episode", "Only anime videos have a season and episode.")
    for key, value in changes.items():
        if value is None and key != "language":
            raise ApiError(422, "invalid_request", f"{key} cannot be empty.")
    if "season_id" in changes:
        season = get_or_404(session, Season, changes["season_id"], "The season")
        if season.project_id != source.project_id:
            raise ApiError(409, "wrong_project", "This season belongs to another project.")
    for key, value in changes.items():
        setattr(source, key, value)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ApiError(409, "episode_exists", "This episode already has a video.") from exc
    notify(session, actor.org.id, type="source", project_id=source.project_id, source_id=source.id)
    session.commit()


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: uuid.UUID, actor: Owner, session: Db) -> None:
    """Delete a video and its files. Only an owner can, because the original is lost."""
    source = get_or_404(session, Source, source_id, "The video", lock=True)
    busy = session.scalar(
        select(Job.id).where(Job.source_id == source_id, Job.status.in_(ACTIVE)).limit(1)
    )
    if busy:
        raise ApiError(409, "source_busy", "Cancel the running jobs of this video first.")
    assets = session.scalars(
        select(MediaAsset).where(
            or_(
                MediaAsset.id == source.original_asset_id,
                MediaAsset.parent_asset_id == source.original_asset_id,
            )
        )
    ).all()
    original = next(a for a in assets if a.id == source.original_asset_id)
    audit(
        session,
        actor,
        "source.deleted",
        "source",
        source.id,
        before={"title": source.title, "filename": original.filename, "sha256": original.sha256},
    )
    project_id, keys = source.project_id, [a.storage_key for a in assets]
    session.delete(source)
    session.flush()
    session.delete(original)
    notify(session, actor.org.id, type="source", project_id=project_id, source_id=source_id)
    session.commit()
    for key in keys:
        get_storage().delete(key)
