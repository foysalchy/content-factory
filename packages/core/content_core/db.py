import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

import redis
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session

from .settings import get_settings

log = logging.getLogger(__name__)


@lru_cache
def app_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=10)


@lru_cache
def owner_engine() -> Engine:
    return create_engine(get_settings().owner_database_url, pool_pre_ping=True)


@lru_cache
def redis_client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=5
    )


class CoreSession(Session):
    """Session that applies the tenant to every transaction and sends change events on commit."""


@event.listens_for(CoreSession, "after_begin")
def _apply_org(session: Session, _transaction, connection) -> None:
    org_id = session.info.get("org_id")
    if org_id:
        connection.execute(
            text("select set_config('app.org_id', :org, true)"), {"org": str(org_id)}
        )


@event.listens_for(CoreSession, "after_commit")
def _publish_changes(session: Session) -> None:
    changes = session.info.pop("changes", [])
    for org_id, payload in changes:
        try:
            redis_client().publish(f"org:{org_id}", json.dumps(payload))
        except redis.RedisError:
            # Live updates are best effort. The UI also refreshes on a timer.
            log.warning("could not publish change event", exc_info=True)


@event.listens_for(CoreSession, "after_rollback")
def _drop_changes(session: Session) -> None:
    session.info.pop("changes", None)


def notify(session: Session, org_id: uuid.UUID, **payload) -> None:
    """Queue a change event that goes to the browser once the transaction commits."""
    clean = {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in payload.items()}
    session.info.setdefault("changes", []).append((org_id, clean))


def app_session(org_id: uuid.UUID | None = None) -> CoreSession:
    return CoreSession(app_engine(), expire_on_commit=False, info={"org_id": org_id})


@contextmanager
def owner_session() -> Iterator[CoreSession]:
    with CoreSession(owner_engine(), expire_on_commit=False) as session:
        yield session
