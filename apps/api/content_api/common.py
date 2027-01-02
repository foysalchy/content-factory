import base64
import binascii
import json
import uuid
from datetime import datetime
from typing import Any

from content_core.models import AuditLog
from fastapi.encoders import jsonable_encoder
from sqlalchemy import Select, tuple_
from sqlalchemy.orm import Session

from .errors import ApiError, not_found
from .security import Actor


def get_or_404(session: Session, model: type, row_id: uuid.UUID, what: str, *, lock=False) -> Any:
    row = session.get(model, row_id, with_for_update=True if lock else None)
    if row is None:
        raise not_found(what)
    return row


def audit(
    session: Session,
    actor: Actor,
    action: str,
    entity: str,
    entity_id: uuid.UUID,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    session.add(
        AuditLog(
            org_id=actor.org.id,
            actor_id=actor.user.id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            before=jsonable_encoder(before),
            after=jsonable_encoder(after),
        )
    )


def page(session: Session, query: Select, model: Any, cursor: str | None, limit: int):
    """Newest first. Returns the rows and the cursor of the next page."""
    if cursor:
        try:
            created, row_id = json.loads(base64.urlsafe_b64decode(cursor))
            position = (datetime.fromisoformat(created), uuid.UUID(row_id))
        except (ValueError, TypeError, binascii.Error) as exc:
            raise ApiError(400, "invalid_cursor", "The page link is not valid.") from exc
        query = query.where(tuple_(model.created_at, model.id) < position)
    rows = session.execute(
        query.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1)
    ).all()
    following = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1][0]
        raw = json.dumps([last.created_at.isoformat(), str(last.id)]).encode()
        following = base64.urlsafe_b64encode(raw).decode()
    return rows, following
