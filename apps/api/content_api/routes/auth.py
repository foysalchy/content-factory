import uuid

from content_core.models import Membership, Organization, User, UserSession
from content_core.settings import get_settings
from fastapi import APIRouter, Response
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..common import audit
from ..errors import ApiError, not_found
from ..schemas import (
    LoginIn,
    MemberIn,
    MemberOut,
    MemberPatch,
    MeOut,
    OrganizationIn,
    PasswordIn,
    RegisterIn,
    SetupOut,
)
from ..security import (
    COOKIE,
    CurrentActor,
    Db,
    Owner,
    PublicDb,
    close_sessions,
    hash_password,
    limit_logins,
    open_session,
    password_matches,
    record_login,
)

router = APIRouter(tags=["identity"])


def _registration_open(session: Session) -> bool:
    return get_settings().allow_registration or not session.scalar(select(User.id).limit(1))


@router.get("/auth/setup")
def setup(session: PublicDb) -> SetupOut:
    return SetupOut(registration_open=_registration_open(session))


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, response: Response, session: PublicDb) -> None:
    # One at a time, so two people cannot both become the first user.
    session.execute(text("select pg_advisory_xact_lock(7001)"))
    if not _registration_open(session):
        raise ApiError(403, "registration_closed", "Ask an owner to add you as a member.")
    first = not session.scalar(select(User.id).limit(1))
    user = User(
        id=uuid.uuid4(),
        email=body.email.lower(),
        name=body.name,
        password_hash=hash_password(body.password),
        is_platform_admin=first,
    )
    org = Organization(id=uuid.uuid4(), name=body.organization)
    session.add_all([user, org])
    try:
        session.flush()
    except IntegrityError as exc:
        raise ApiError(409, "email_taken", "This email already has an account.") from exc
    session.add(Membership(org_id=org.id, user_id=user.id, role="owner"))
    open_session(session, response, user)
    session.commit()


@router.post("/auth/login", status_code=204)
def login(body: LoginIn, response: Response, session: PublicDb) -> None:
    email = body.email.lower()
    limit_logins(email)
    user = session.scalar(select(User).where(User.email == email, User.status == "active"))
    ok = password_matches(user, body.password)
    record_login(email, ok)
    if not ok:
        raise ApiError(401, "wrong_login", "The email or password is wrong.")
    open_session(session, response, user)
    session.commit()


@router.post("/auth/logout", status_code=204)
def logout(actor: CurrentActor, response: Response, session: PublicDb) -> None:
    session.delete(session.get_one(UserSession, actor.session_id))
    session.commit()
    response.delete_cookie(COOKIE)


@router.get("/auth/me")
def me(actor: CurrentActor) -> MeOut:
    return MeOut(
        user_id=actor.user.id,
        email=actor.user.email,
        name=actor.user.name,
        role=actor.role,
        org_id=actor.org.id,
        organization=actor.org.name,
        is_platform_admin=actor.user.is_platform_admin,
    )


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordIn, actor: CurrentActor, session: Db) -> None:
    user = session.get_one(User, actor.user.id)
    if not password_matches(user, body.current_password):
        raise ApiError(400, "wrong_password", "The current password is wrong.")
    user.password_hash = hash_password(body.new_password)
    close_sessions(session, user.id, keep=actor.session_id)
    session.commit()


@router.patch("/organization", status_code=204)
def rename_organization(body: OrganizationIn, actor: Owner, session: Db) -> None:
    session.get_one(Organization, actor.org.id).name = body.name
    session.commit()


def _member_out(user: User, membership: Membership) -> MemberOut:
    return MemberOut(
        user_id=user.id,
        email=user.email,
        name=user.name,
        role=membership.role,
        created_at=membership.created_at,
    )


@router.get("/members")
def members(actor: CurrentActor, session: Db) -> list[MemberOut]:
    rows = session.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.org_id == actor.org.id)
        .order_by(Membership.created_at)
    )
    return [_member_out(*row) for row in rows]


@router.post("/members", status_code=201)
def add_member(body: MemberIn, actor: Owner, session: Db) -> MemberOut:
    user = User(
        id=uuid.uuid4(),
        email=body.email.lower(),
        name=body.name,
        password_hash=hash_password(body.password),
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ApiError(409, "email_taken", "This email already has an account.") from exc
    membership = Membership(org_id=actor.org.id, user_id=user.id, role=body.role)
    session.add(membership)
    audit(session, actor, "member.added", "user", user.id, after={"role": body.role})
    session.commit()
    return _member_out(user, membership)


def _membership(session: Session, actor, user_id: uuid.UUID) -> Membership:
    # Locks all owners, so two requests cannot remove the last two at once.
    owners = session.scalars(
        select(Membership)
        .where(Membership.org_id == actor.org.id, Membership.role == "owner")
        .with_for_update()
    ).all()
    membership = session.scalar(
        select(Membership).where(Membership.org_id == actor.org.id, Membership.user_id == user_id)
    )
    if not membership:
        raise not_found("The member")
    if membership.role == "owner" and len(owners) == 1:
        raise ApiError(409, "last_owner", "There must be at least one owner.")
    return membership


@router.patch("/members/{user_id}", status_code=204)
def change_role(user_id: uuid.UUID, body: MemberPatch, actor: Owner, session: Db) -> None:
    membership = _membership(session, actor, user_id)
    audit(
        session,
        actor,
        "member.role_changed",
        "user",
        user_id,
        before={"role": membership.role},
        after={"role": body.role},
    )
    membership.role = body.role
    session.commit()


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: uuid.UUID, actor: Owner, session: Db) -> None:
    membership = _membership(session, actor, user_id)
    audit(session, actor, "member.removed", "user", user_id, before={"role": membership.role})
    session.delete(membership)
    session.flush()
    if not session.scalar(select(func.count()).where(Membership.user_id == user_id)):
        # The account belongs to this organization only, so its email becomes free again.
        session.delete(session.get_one(User, user_id))
    session.commit()
