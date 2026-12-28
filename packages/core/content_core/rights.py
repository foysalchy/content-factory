"""One place that decides whether a video may be processed or published."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import SourceRights

Purpose = Literal["process", "publish"]


def effective_rights(
    session: Session,
    project_id: uuid.UUID,
    season_id: uuid.UUID | None = None,
    source_id: uuid.UUID | None = None,
) -> SourceRights | None:
    scopes = [SourceRights.season_id.is_(None) & SourceRights.source_id.is_(None)]
    if season_id:
        scopes.append(SourceRights.season_id == season_id)
    if source_id:
        scopes.append(SourceRights.source_id == source_id)
    rows = session.scalars(
        select(SourceRights).where(SourceRights.project_id == project_id, or_(*scopes))
    ).all()
    return max(rows, key=lambda r: (r.source_id is not None, r.season_id is not None), default=None)


def rights_problem(rights: SourceRights | None, purpose: Purpose) -> tuple[str, str] | None:
    """Return (code, message) when the purpose is not allowed."""
    if rights is None:
        return "rights_not_confirmed", "Confirm the permission details before uploading videos."
    if rights.expires_at and rights.expires_at <= datetime.now(UTC):
        return "rights_expired", "The permission for this video has expired."
    if purpose == "publish" and not rights.publishing_allowed:
        return "publishing_not_allowed", "The permission does not cover publishing."
    return None
