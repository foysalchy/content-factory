from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

GIB = 1024**3
MIB = 1024**2


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # The API connects as a restricted role, so row-level security applies to it.
    # Migrations, workers and the dispatcher use the owner role.
    database_url: str = "postgresql+psycopg://cf_app:cf_app@localhost:5432/content_factory"
    owner_database_url: str = (
        "postgresql+psycopg://cf_owner:cf_owner@localhost:5432/content_factory"
    )
    app_db_password: str = "cf_app"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint: str = "http://localhost:8333"
    # The address the browser uses. Signed URLs contain the host, so it must match exactly.
    s3_public_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "content-factory"
    s3_secret_key: str = "content-factory-secret"
    s3_bucket: str = "content-factory"
    s3_region: str = "us-east-1"
    storage_data_path: str | None = None

    web_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    cookie_secure: bool = False
    session_days: int = 14
    # Off by default: the first account can always be created, later ones are added by an owner.
    allow_registration: bool = False

    max_upload_bytes: int = 20 * GIB
    upload_part_bytes: int = 32 * MIB
    upload_expire_days: int = 7
    disk_reserve_bytes: int = 5 * GIB
    evidence_max_bytes: int = 20 * MIB

    job_heartbeat_seconds: float = 5
    job_stale_seconds: float = 45
    job_retry_base_seconds: float = 10
    job_requeue_seconds: float = 600
    dispatcher_poll_seconds: float = 1

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.web_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
