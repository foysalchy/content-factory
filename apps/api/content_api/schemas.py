import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Password = Annotated[str, StringConstraints(min_length=10, max_length=200)]
Language = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z]{2,3}$")
]
Role = Literal["owner", "editor", "reviewer", "viewer"]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


# Accounts


class SetupOut(BaseModel):
    registration_open: bool


class RegisterIn(BaseModel):
    email: EmailStr
    name: Name
    password: Password
    organization: Name


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class MeOut(BaseModel):
    user_id: uuid.UUID
    email: str
    name: str
    role: Role
    org_id: uuid.UUID
    organization: str
    is_platform_admin: bool


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: Password


class OrganizationIn(BaseModel):
    name: Name


class MemberIn(BaseModel):
    email: EmailStr
    name: Name
    password: Password
    role: Role


class MemberPatch(BaseModel):
    role: Role


class MemberOut(Out):
    user_id: uuid.UUID
    email: str
    name: str
    role: Role
    created_at: datetime


# Rights


class RightsIn(BaseModel):
    ownership_status: Literal["owned", "licensed", "permission_granted", "public_domain"]
    license_type: Note = ""
    permission_details: Note = ""
    commercial_use: bool = False
    publishing_allowed: bool = False
    territories: list[Name] = Field(default_factory=list, max_length=250)
    expires_at: AwareDatetime | None = None
    evidence_asset_id: uuid.UUID | None = None
    confirmed: Literal[True] = Field(description="The user states that the details are true")

    @model_validator(mode="after")
    def explain_permission(self):
        needs = self.ownership_status in ("licensed", "permission_granted")
        if needs and not self.permission_details:
            raise ValueError("Write who gave the permission and what it covers")
        return self


class RightsOut(Out):
    id: uuid.UUID
    season_id: uuid.UUID | None
    source_id: uuid.UUID | None
    ownership_status: str
    license_type: str
    permission_details: str
    commercial_use: bool
    publishing_allowed: bool
    territories: list[str]
    expires_at: datetime | None
    evidence_asset_id: uuid.UUID | None
    confirmed_at: datetime


class RightsState(BaseModel):
    """The rights that apply here, and what they allow."""

    rights: RightsOut | None
    scope: Literal["project", "season", "source"] | None
    can_process: bool
    can_publish: bool
    problem: str | None


class EvidenceOut(BaseModel):
    id: uuid.UUID
    filename: str


class UrlOut(BaseModel):
    url: str


# Projects


class ProjectIn(BaseModel):
    name: Name
    kind: Literal["movie", "anime"]
    description: Note = ""
    source_language: Language | None = None
    target_language: Language = "bn"


class ProjectPatch(BaseModel):
    name: Name | None = None
    description: Note | None = None
    source_language: Language | None = None
    target_language: Language | None = None
    status: Literal["active", "archived"] | None = None


class ProjectOut(Out):
    id: uuid.UUID
    name: str
    kind: str
    description: str
    source_language: str | None
    target_language: str
    status: str
    created_at: datetime


class ProjectSummary(ProjectOut):
    video_count: int
    total_bytes: int
    rights_ok: bool


class SeasonIn(BaseModel):
    number: int = Field(ge=0, le=999)
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class SeasonPatch(BaseModel):
    number: int | None = Field(default=None, ge=0, le=999)
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None


class SeasonOut(Out):
    id: uuid.UUID
    number: int
    title: str
    rights: RightsState


# Sources


class SourceOut(Out):
    id: uuid.UUID
    project_id: uuid.UUID
    season_id: uuid.UUID | None
    episode_no: int | None
    title: str
    status: str
    duration_ms: int | None
    width: int | None
    height: int | None
    fps: float | None
    language: str | None
    bytes: int
    filename: str
    poster_url: str | None
    created_at: datetime


class LibraryItem(SourceOut):
    project_name: str
    project_kind: str
    season_number: int | None


class SourceDetail(LibraryItem):
    media_info: dict[str, Any]
    sha256: str | None
    rights: RightsState


class SourcePatch(BaseModel):
    title: Name | None = None
    language: Language | None = None
    season_id: uuid.UUID | None = None
    episode_no: int | None = Field(default=None, ge=0, le=9999)


class ProjectDetail(ProjectOut):
    rights: RightsState
    seasons: list[SeasonOut]
    sources: list[SourceOut]


# Uploads


class UploadIn(BaseModel):
    filename: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    bytes: int = Field(gt=0)
    last_modified: int = 0
    title: Name
    language: Language | None = None
    season_id: uuid.UUID | None = None
    episode_no: int | None = Field(default=None, ge=0, le=9999)


class PartOut(BaseModel):
    part_no: int
    sha256: str | None


class UploadOut(Out):
    id: uuid.UUID
    project_id: uuid.UUID
    season_id: uuid.UUID | None
    episode_no: int | None
    title: str
    filename: str
    bytes: int
    part_bytes: int
    part_count: int
    status: str
    source_id: uuid.UUID | None
    created_at: datetime


class UploadState(UploadOut):
    parts: list[PartOut]


class SignIn(BaseModel):
    part_numbers: list[int] = Field(min_length=1, max_length=50)


class SignOut(BaseModel):
    urls: dict[int, str]


class PartIn(BaseModel):
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None


# Workflow


class JobOut(Out):
    id: uuid.UUID
    run_id: uuid.UUID
    project_id: uuid.UUID
    source_id: uuid.UUID | None
    worker_type: str
    queue: str
    model_used: str | None
    status: str
    progress: int
    retry_count: int
    max_retries: int
    estimated_cost_usd: Decimal
    error_code: str | None
    error_message: str | None
    worker_name: str | None
    output_asset_id: uuid.UUID | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobListItem(JobOut):
    project_name: str
    source_title: str | None


class AttemptOut(Out):
    attempt_no: int
    worker_name: str
    outcome: str | None
    error_code: str | None
    error_log: str | None
    duration_ms: int | None
    created_at: datetime


class JobDetail(JobListItem):
    result: dict[str, Any] | None
    attempts: list[AttemptOut]


class RunOut(Out):
    id: uuid.UUID
    pipeline_key: str
    pipeline_version: int
    status: str
    created_at: datetime
    finished_at: datetime | None
    jobs: list[JobOut]


# Operations


class QueueOut(BaseModel):
    name: str
    paused: bool
    pending: int
    processing: int
    workers_online: int


class WorkerOut(BaseModel):
    name: str
    queues: list[str]
    concurrency: int
    started_at: datetime
    last_seen_at: datetime
    online: bool
    running_jobs: int


class WorkersOut(BaseModel):
    queues: list[QueueOut]
    workers: list[WorkerOut]


class QueueIn(BaseModel):
    paused: bool


class DiskOut(BaseModel):
    free_bytes: int
    total_bytes: int
    low: bool


class DashboardOut(BaseModel):
    projects: int
    videos: int
    video_bytes: int
    jobs: dict[str, int]
    workers_online: int
    disk: DiskOut | None
    projects_without_rights: int
    unfinished_uploads: int
