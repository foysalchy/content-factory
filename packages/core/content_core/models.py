import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("owner", "editor", "reviewer", "viewer")
JOB_STATUSES = ("pending", "processing", "completed", "failed", "cancelled", "needs_review")
RUN_STATUSES = JOB_STATUSES
OWNERSHIP_STATUSES = ("owned", "licensed", "permission_granted", "public_domain")


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[str]: ARRAY(String),
        str: Text,
    }


def one_of(column: str, values: tuple[str, ...]) -> CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} in ({allowed})", name=column)


class Row:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class OrgRow(Row):
    """Customer data. Every table built on this gets a row-level security policy."""

    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )


# Accounts


class Organization(Row, Base):
    __tablename__ = "organizations"
    name: Mapped[str]
    plan: Mapped[str] = mapped_column(default="self_hosted")
    monthly_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))


class User(Row, Base):
    __tablename__ = "users"
    __table_args__ = (one_of("status", ("active", "disabled")),)
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    password_hash: Mapped[str]
    status: Mapped[str] = mapped_column(default="active")
    # Can see and pause the shared workers of this installation.
    is_platform_admin: Mapped[bool] = mapped_column(default=False)


class Membership(Row, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("org_id", "user_id"), one_of("role", ROLES))
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str]


class UserSession(Row, Base):
    __tablename__ = "sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(unique=True)
    expires_at: Mapped[datetime]


# Library


class Project(OrgRow, Base):
    __tablename__ = "projects"
    __table_args__ = (
        one_of("kind", ("movie", "anime")),
        one_of("status", ("active", "archived")),
    )
    name: Mapped[str]
    kind: Mapped[str]
    description: Mapped[str] = mapped_column(default="")
    source_language: Mapped[str | None]
    target_language: Mapped[str] = mapped_column(default="bn")
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(default="active")


class Season(OrgRow, Base):
    __tablename__ = "seasons"
    __table_args__ = (
        UniqueConstraint("project_id", "number"),
        CheckConstraint("number >= 0", name="number"),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    number: Mapped[int]
    title: Mapped[str] = mapped_column(default="")


class MediaAsset(OrgRow, Base):
    __tablename__ = "media_assets"
    __table_args__ = (one_of("kind", ("original", "poster", "evidence")),)
    kind: Mapped[str]
    storage_key: Mapped[str] = mapped_column(unique=True)
    filename: Mapped[str]
    mime: Mapped[str]
    bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(index=True)
    # Once true, a database trigger refuses any change to the file's identity.
    immutable: Mapped[bool] = mapped_column(default=False)
    parent_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_assets.id", ondelete="CASCADE")
    )


class Source(OrgRow, Base):
    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("season_id", "episode_no"),
        CheckConstraint("(season_id is null) = (episode_no is null)", name="episode"),
        one_of("status", ("processing", "ready", "failed")),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    season_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("seasons.id"))
    episode_no: Mapped[int | None]
    title: Mapped[str]
    original_asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("media_assets.id"))
    poster_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_assets.id", ondelete="SET NULL")
    )
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int | None]
    height: Mapped[int | None]
    fps: Mapped[float | None] = mapped_column(Float)
    language: Mapped[str | None]
    media_info: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[str] = mapped_column(default="processing")


class SourceRights(OrgRow, Base):
    """Permission for a project, season or single source. The narrowest scope wins."""

    __tablename__ = "source_rights"
    __table_args__ = (
        one_of("ownership_status", OWNERSHIP_STATUSES),
        CheckConstraint("season_id is null or source_id is null", name="scope"),
        Index(
            "uq_source_rights_scope",
            "project_id",
            "season_id",
            "source_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    season_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE")
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE")
    )
    ownership_status: Mapped[str]
    license_type: Mapped[str] = mapped_column(default="")
    permission_details: Mapped[str] = mapped_column(default="")
    commercial_use: Mapped[bool] = mapped_column(default=False)
    publishing_allowed: Mapped[bool] = mapped_column(default=False)
    territories: Mapped[list[str]] = mapped_column(default=list)
    expires_at: Mapped[datetime | None]
    evidence_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_assets.id", ondelete="SET NULL")
    )
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    confirmed_at: Mapped[datetime]


class Upload(OrgRow, Base):
    __tablename__ = "uploads"
    __table_args__ = (
        one_of("status", ("uploading", "completed", "aborted")),
        Index(
            "uq_uploads_active_episode",
            "season_id",
            "episode_no",
            unique=True,
            postgresql_where=text("status = 'uploading' and season_id is not null"),
        ),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    season_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE")
    )
    episode_no: Mapped[int | None]
    title: Mapped[str]
    language: Mapped[str | None]
    filename: Mapped[str]
    mime: Mapped[str]
    bytes: Mapped[int] = mapped_column(BigInteger)
    # Name, size and modified time, so choosing the same file again resumes the upload.
    fingerprint: Mapped[str]
    part_bytes: Mapped[int]
    part_count: Mapped[int]
    storage_key: Mapped[str]
    storage_upload_id: Mapped[str]
    status: Mapped[str] = mapped_column(default="uploading")
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class UploadPart(OrgRow, Base):
    __tablename__ = "upload_parts"
    __table_args__ = (UniqueConstraint("upload_id", "part_no"),)
    upload_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))
    part_no: Mapped[int]
    # Hashed in the browser before sending. Null when the browser cannot hash.
    sha256: Mapped[str | None]


# Workflow


class WorkflowRun(OrgRow, Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        UniqueConstraint("org_id", "idempotency_key"),
        one_of("status", RUN_STATUSES),
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    pipeline_key: Mapped[str]
    pipeline_version: Mapped[int]
    plan: Mapped[dict[str, Any]]
    idempotency_key: Mapped[str]
    status: Mapped[str] = mapped_column(default="pending")
    finished_at: Mapped[datetime | None]


class Job(OrgRow, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("org_id", "idempotency_key"),
        one_of("status", JOB_STATUSES),
        CheckConstraint("progress between 0 and 100", name="progress"),
        Index("ix_jobs_status_queue", "status", "queue"),
        Index("ix_jobs_org_created", "org_id", "created_at", "id"),
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE")
    )
    worker_type: Mapped[str]
    queue: Mapped[str]
    model_used: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="pending")
    progress: Mapped[int] = mapped_column(default=0)
    # Counts every claim. A worker that lost its claim cannot write a result.
    attempt_no: Mapped[int] = mapped_column(default=0)
    retry_count: Mapped[int] = mapped_column(default=0)
    max_retries: Mapped[int] = mapped_column(default=3)
    idempotency_key: Mapped[str]
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    result: Mapped[dict[str, Any] | None]
    output_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_assets.id", ondelete="SET NULL")
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    worker_name: Mapped[str | None]
    queued_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]


class JobDependency(OrgRow, Base):
    __tablename__ = "job_dependencies"
    __table_args__ = (UniqueConstraint("job_id", "depends_on_job_id"),)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    depends_on_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), index=True
    )


class JobAttempt(OrgRow, Base):
    __tablename__ = "job_attempts"
    __table_args__ = (UniqueConstraint("job_id", "attempt_no"),)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    attempt_no: Mapped[int]
    worker_name: Mapped[str]
    outcome: Mapped[str | None]
    error_code: Mapped[str | None]
    error_log: Mapped[str | None]
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)


class OutboxEvent(Row, Base):
    """Queue messages, saved with the state change that caused them."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_waiting",
            "available_at",
            postgresql_where=text("dispatched_at is null"),
        ),
    )
    topic: Mapped[str]
    payload: Mapped[dict[str, Any]]
    available_at: Mapped[datetime] = mapped_column(server_default=func.now())
    dispatched_at: Mapped[datetime | None]


class WorkerNode(Row, Base):
    __tablename__ = "workers"
    name: Mapped[str] = mapped_column(unique=True)
    queues: Mapped[list[str]]
    concurrency: Mapped[int]
    started_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]


class QueueControl(Row, Base):
    __tablename__ = "queue_controls"
    queue: Mapped[str] = mapped_column(unique=True)
    paused: Mapped[bool] = mapped_column(default=False)


class AuditLog(OrgRow, Base):
    __tablename__ = "audit_log"
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str]
    entity: Mapped[str]
    entity_id: Mapped[uuid.UUID]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]


ORG_TABLES = sorted(
    m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, OrgRow)
)
