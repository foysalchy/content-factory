import uuid
from datetime import UTC, datetime
from pathlib import PurePath

from content_core.db import notify
from content_core.models import MediaAsset, Project, Season, Source, SourceRights, Upload
from content_core.rights import effective_rights, rights_problem
from content_core.settings import get_settings
from content_core.storage import get_storage
from fastapi import APIRouter, File, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..common import audit, get_or_404, page
from ..errors import ApiError
from ..schemas import (
    EvidenceOut,
    Page,
    ProjectDetail,
    ProjectIn,
    ProjectOut,
    ProjectPatch,
    ProjectSummary,
    RightsIn,
    RightsOut,
    RightsState,
    SeasonIn,
    SeasonOut,
    SeasonPatch,
    UrlOut,
)
from ..security import Actor, CurrentActor, Db, Editor
from .sources import source_out, source_query

router = APIRouter(tags=["projects"])

EVIDENCE_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def rights_state(
    session: Session,
    project_id: uuid.UUID,
    season_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
) -> RightsState:
    rights = effective_rights(session, project_id, season_id, source_id)
    process = rights_problem(rights, "process")
    publish = rights_problem(rights, "publish")
    scope = None
    if rights:
        scope = "source" if rights.source_id else "season" if rights.season_id else "project"
    return RightsState(
        rights=RightsOut.model_validate(rights) if rights else None,
        scope=scope,
        can_process=process is None,
        can_publish=publish is None,
        problem=(process or publish or (None, None))[1],
    )


@router.get("/projects")
def list_projects(
    session: Db,
    status: str = "active",
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=100),
) -> Page[ProjectSummary]:
    totals = (
        select(
            Source.project_id,
            func.count().label("videos"),
            func.sum(MediaAsset.bytes).label("bytes"),
        )
        .join(MediaAsset, MediaAsset.id == Source.original_asset_id)
        .group_by(Source.project_id)
        .subquery()
    )
    query = (
        select(Project, totals.c.videos, totals.c.bytes)
        .outerjoin(totals, totals.c.project_id == Project.id)
        .where(Project.status == status)
    )
    rows, following = page(session, query, Project, cursor, limit)
    items = [
        ProjectSummary(
            **ProjectOut.model_validate(project).model_dump(),
            video_count=videos or 0,
            total_bytes=int(size or 0),
            rights_ok=rights_problem(effective_rights(session, project.id), "process") is None,
        )
        for project, videos, size in rows
    ]
    return Page(items=items, next_cursor=following)


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, actor: Editor, session: Db) -> ProjectOut:
    project = Project(id=uuid.uuid4(), org_id=actor.org.id, **body.model_dump())
    session.add(project)
    session.flush()
    if project.kind == "anime":
        session.add(Season(org_id=actor.org.id, project_id=project.id, number=1))
    audit(session, actor, "project.created", "project", project.id, after=body.model_dump())
    session.commit()
    return ProjectOut.model_validate(project)


@router.get("/projects/{project_id}")
def get_project(project_id: uuid.UUID, session: Db) -> ProjectDetail:
    project = get_or_404(session, Project, project_id, "The project")
    seasons = session.scalars(
        select(Season).where(Season.project_id == project_id).order_by(Season.number)
    ).all()
    sources = session.execute(
        source_query()
        .where(Source.project_id == project_id)
        .order_by(Source.episode_no, Source.created_at)
    ).all()
    return ProjectDetail(
        **ProjectOut.model_validate(project).model_dump(),
        rights=rights_state(session, project_id),
        seasons=[
            SeasonOut(
                id=s.id,
                number=s.number,
                title=s.title,
                rights=rights_state(session, project_id, s.id),
            )
            for s in seasons
        ],
        sources=[source_out(row) for row in sources],
    )


@router.patch("/projects/{project_id}")
def update_project(
    project_id: uuid.UUID, body: ProjectPatch, actor: Editor, session: Db
) -> ProjectOut:
    project = get_or_404(session, Project, project_id, "The project")
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key != "source_language":
            raise ApiError(422, "invalid_request", f"{key} cannot be empty.")
    before = {key: getattr(project, key) for key in changes}
    for key, value in changes.items():
        setattr(project, key, value)
    audit(session, actor, "project.updated", "project", project.id, before, changes)
    notify(session, actor.org.id, type="project", project_id=project.id)
    session.commit()
    return ProjectOut.model_validate(project)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: uuid.UUID, actor: Editor, session: Db) -> None:
    project = get_or_404(session, Project, project_id, "The project", lock=True)
    in_use = session.scalar(select(Source.id).where(Source.project_id == project_id).limit(1))
    uploading = session.scalar(
        select(Upload.id)
        .where(Upload.project_id == project_id, Upload.status == "uploading")
        .limit(1)
    )
    if in_use or uploading:
        raise ApiError(
            409, "project_not_empty", "This project has videos. Archive it, or delete them first."
        )
    audit(session, actor, "project.deleted", "project", project.id, before={"name": project.name})
    session.delete(project)
    session.commit()


# Seasons


def _save_season(session: Session) -> None:
    try:
        session.flush()
    except IntegrityError as exc:
        raise ApiError(409, "season_exists", "This season number already exists.") from exc


@router.post("/projects/{project_id}/seasons", status_code=201)
def create_season(project_id: uuid.UUID, body: SeasonIn, actor: Editor, session: Db) -> SeasonOut:
    project = get_or_404(session, Project, project_id, "The project")
    if project.kind != "anime":
        raise ApiError(409, "not_an_anime", "Only anime projects have seasons.")
    season = Season(
        id=uuid.uuid4(), org_id=actor.org.id, project_id=project_id, **body.model_dump()
    )
    session.add(season)
    _save_season(session)
    notify(session, actor.org.id, type="project", project_id=project_id)
    session.commit()
    return SeasonOut(
        id=season.id,
        number=season.number,
        title=season.title,
        rights=rights_state(session, project_id, season.id),
    )


@router.patch("/seasons/{season_id}", status_code=204)
def update_season(season_id: uuid.UUID, body: SeasonPatch, actor: Editor, session: Db) -> None:
    season = get_or_404(session, Season, season_id, "The season")
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(season, key, value)
    _save_season(session)
    notify(session, actor.org.id, type="project", project_id=season.project_id)
    session.commit()


@router.delete("/seasons/{season_id}", status_code=204)
def delete_season(season_id: uuid.UUID, actor: Editor, session: Db) -> None:
    season = get_or_404(session, Season, season_id, "The season", lock=True)
    in_use = session.scalar(select(Source.id).where(Source.season_id == season_id).limit(1))
    uploading = session.scalar(
        select(Upload.id)
        .where(Upload.season_id == season_id, Upload.status == "uploading")
        .limit(1)
    )
    if in_use or uploading:
        raise ApiError(409, "season_not_empty", "Delete the episodes of this season first.")
    session.delete(season)
    notify(session, actor.org.id, type="project", project_id=season.project_id)
    session.commit()


# Rights


def _save_rights(
    session: Session,
    actor: Actor,
    body: RightsIn,
    project_id: uuid.UUID,
    season_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
) -> RightsState:
    if body.expires_at and body.expires_at <= datetime.now(UTC):
        raise ApiError(422, "rights_expired", "The expiry date is in the past.")
    if body.evidence_asset_id:
        asset = get_or_404(session, MediaAsset, body.evidence_asset_id, "The permission file")
        if asset.kind != "evidence":
            raise ApiError(422, "invalid_request", "This file is not a permission document.")
    # Locks the project, so two saves cannot both insert.
    get_or_404(session, Project, project_id, "The project", lock=True)
    rights = session.scalar(
        select(SourceRights).where(
            SourceRights.project_id == project_id,
            SourceRights.season_id.is_not_distinct_from(season_id),
            SourceRights.source_id.is_not_distinct_from(source_id),
        )
    )
    before = RightsOut.model_validate(rights).model_dump() if rights else None
    if not rights:
        rights = SourceRights(
            id=uuid.uuid4(),
            org_id=actor.org.id,
            project_id=project_id,
            season_id=season_id,
            source_id=source_id,
        )
        session.add(rights)
    values = body.model_dump(exclude={"confirmed"})
    for key, value in values.items():
        setattr(rights, key, value)
    rights.confirmed_by = actor.user.id
    rights.confirmed_at = datetime.now(UTC)
    session.flush()
    audit(session, actor, "rights.confirmed", "source_rights", rights.id, before, values)
    notify(session, actor.org.id, type="project", project_id=project_id, source_id=source_id)
    session.commit()
    return rights_state(session, project_id, season_id, source_id)


@router.put("/projects/{project_id}/rights")
def set_project_rights(
    project_id: uuid.UUID, body: RightsIn, actor: Editor, session: Db
) -> RightsState:
    return _save_rights(session, actor, body, project_id)


@router.put("/seasons/{season_id}/rights")
def set_season_rights(
    season_id: uuid.UUID, body: RightsIn, actor: Editor, session: Db
) -> RightsState:
    season = get_or_404(session, Season, season_id, "The season")
    return _save_rights(session, actor, body, season.project_id, season_id=season_id)


@router.put("/sources/{source_id}/rights")
def set_source_rights(
    source_id: uuid.UUID, body: RightsIn, actor: Editor, session: Db
) -> RightsState:
    source = get_or_404(session, Source, source_id, "The video")
    return _save_rights(session, actor, body, source.project_id, source_id=source_id)


def _remove_override(session: Session, actor: Actor, project_id: uuid.UUID, scope) -> None:
    rights = session.scalar(select(SourceRights).where(scope))
    if rights:
        before = RightsOut.model_validate(rights).model_dump()
        audit(session, actor, "rights.removed", "source_rights", rights.id, before)
        session.delete(rights)
        notify(session, actor.org.id, type="project", project_id=project_id)
        session.commit()


@router.delete("/seasons/{season_id}/rights", status_code=204)
def clear_season_rights(season_id: uuid.UUID, actor: Editor, session: Db) -> None:
    season = get_or_404(session, Season, season_id, "The season")
    _remove_override(session, actor, season.project_id, SourceRights.season_id == season_id)


@router.delete("/sources/{source_id}/rights", status_code=204)
def clear_source_rights(source_id: uuid.UUID, actor: Editor, session: Db) -> None:
    source = get_or_404(session, Source, source_id, "The video")
    _remove_override(session, actor, source.project_id, SourceRights.source_id == source_id)


@router.post("/evidence", status_code=201)
def upload_evidence(actor: Editor, session: Db, file: UploadFile = File()) -> EvidenceOut:
    """Store a permission document, such as a signed license."""
    name = PurePath(file.filename or "file").name
    suffix = PurePath(name).suffix.lower()
    if suffix not in EVIDENCE_TYPES:
        raise ApiError(415, "unsupported_file", "Use a PDF, PNG, JPG or WebP file.")
    limit = get_settings().evidence_max_bytes
    data = file.file.read(limit + 1)
    if not data or len(data) > limit:
        raise ApiError(413, "file_too_large", f"Use a file up to {limit // 1024**2} MB.")
    asset_id = uuid.uuid4()
    asset = MediaAsset(
        id=asset_id,
        org_id=actor.org.id,
        kind="evidence",
        storage_key=f"{actor.org.id}/evidence/{asset_id}{suffix}",
        filename=name,
        mime=EVIDENCE_TYPES[suffix],
        bytes=len(data),
    )
    get_storage().put(asset.storage_key, data, asset.mime)
    session.add(asset)
    session.commit()
    return EvidenceOut(id=asset.id, filename=asset.filename)


@router.get("/assets/{asset_id}/url")
def asset_url(asset_id: uuid.UUID, _actor: CurrentActor, session: Db) -> UrlOut:
    asset = get_or_404(session, MediaAsset, asset_id, "The file")
    return UrlOut(url=get_storage().url(asset.storage_key))
