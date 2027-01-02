import hashlib
import secrets
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

import redis
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from content_core.db import CoreSession, app_session, redis_client
from content_core.models import ROLES, Membership, Organization, User, UserSession
from content_core.settings import get_settings
from fastapi import Depends, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .errors import ApiError

COOKIE = "cf_session"
_hasher = PasswordHasher()
# Compared against when the email is unknown, so both cases take the same time.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


@dataclass(frozen=True)
class Actor:
    user: User
    org: Organization
    role: str
    session_id: uuid.UUID


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_matches(user: User | None, password: str) -> bool:
    try:
        return _hasher.verify(user.password_hash if user else _DUMMY_HASH, password) and bool(user)
    except (VerificationError, InvalidHashError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(session: Session, response: Response, user: User) -> None:
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    life = timedelta(days=settings.session_days)
    session.add(
        UserSession(
            user_id=user.id, token_hash=_token_hash(token), expires_at=datetime.now(UTC) + life
        )
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(life.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


def close_sessions(session: Session, user_id: uuid.UUID, keep: uuid.UUID | None = None) -> None:
    query = delete(UserSession).where(UserSession.user_id == user_id)
    session.execute(query.where(UserSession.id != keep) if keep else query)


def find_actor(session: Session, token: str | None) -> Actor | None:
    if not token:
        return None
    row = session.execute(
        select(User, Organization, Membership.role, UserSession.id)
        .join(UserSession, UserSession.user_id == User.id)
        .join(Membership, Membership.user_id == User.id)
        .join(Organization, Organization.id == Membership.org_id)
        .where(
            UserSession.token_hash == _token_hash(token),
            UserSession.expires_at > datetime.now(UTC),
            User.status == "active",
        )
    ).first()
    return Actor(*row) if row else None


def public_db() -> Iterator[CoreSession]:
    with app_session() as session:
        yield session


def current_actor(request: Request) -> Actor:
    with app_session() as session:
        actor = find_actor(session, request.cookies.get(COOKIE))
    if not actor:
        raise ApiError(401, "not_signed_in", "Please sign in.")
    return actor


CurrentActor = Annotated[Actor, Depends(current_actor)]


def org_db(actor: CurrentActor) -> Iterator[CoreSession]:
    """A session that row-level security limits to the signed-in user's organization."""
    with app_session(actor.org.id) as session:
        yield session


PublicDb = Annotated[CoreSession, Depends(public_db)]
Db = Annotated[CoreSession, Depends(org_db)]


def require(role: str):
    """Allow this role and every stronger one."""
    allowed = ROLES[: ROLES.index(role) + 1]

    def check(actor: CurrentActor) -> Actor:
        if actor.role not in allowed:
            raise ApiError(403, "not_allowed", f"This needs the {role} role.")
        return actor

    return Depends(check)


def platform_admin(actor: CurrentActor) -> Actor:
    if not actor.user.is_platform_admin:
        raise ApiError(403, "not_allowed", "Only the administrator of this installation can do it.")
    return actor


Owner = Annotated[Actor, require("owner")]
Editor = Annotated[Actor, require("editor")]
PlatformAdmin = Annotated[Actor, Depends(platform_admin)]


def limit_logins(email: str) -> None:
    """At most 10 failed sign-ins per account in 15 minutes."""
    try:
        count = int(redis_client().get(f"login-failures:{email}") or 0)
    except redis.RedisError:
        return
    if count >= 10:
        raise ApiError(429, "too_many_attempts", "Too many attempts. Try again in 15 minutes.")


def record_login(email: str, ok: bool) -> None:
    key = f"login-failures:{email}"
    try:
        if ok:
            redis_client().delete(key)
        else:
            with redis_client().pipeline() as pipe:
                pipe.incr(key).expire(key, 900, nx=True).execute()
    except redis.RedisError:
        return
