from content_core.db import app_engine, redis_client
from content_core.settings import get_settings
from fastapi import Depends, FastAPI, Request
from sqlalchemy import text

from . import errors
from .routes import auth, projects, sources, uploads, workflow
from .security import current_actor

PREFIX = "/api/v1"

app = FastAPI(
    title="Content Factory API",
    docs_url=f"{PREFIX}/docs",
    openapi_url=f"{PREFIX}/openapi.json",
    redoc_url=None,
)
errors.install(app)


@app.middleware("http")
async def same_origin_writes(request: Request, call_next):
    """Refuse changes that another website tries to make with the user's cookie."""
    origin = request.headers.get("origin")
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and origin
        and origin not in get_settings().origins
    ):
        return errors.error_response(403, "wrong_origin", "This address is not allowed.")
    return await call_next(request)


@app.get("/healthz", tags=["system"])
def health() -> dict[str, str]:
    with app_engine().connect() as conn:
        conn.execute(text("select 1"))
    redis_client().ping()
    return {"status": "ok"}


app.include_router(auth.router, prefix=PREFIX)
# The event stream checks the session itself, so that it does not keep one open.
app.include_router(workflow.router, prefix=PREFIX)
for module in (projects, sources, uploads):
    app.include_router(module.router, prefix=PREFIX, dependencies=[Depends(current_actor)])
