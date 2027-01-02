FROM python:3.13-slim
RUN apt-get update \
  && apt-get install -y --no-install-recommends ffmpeg \
  && rm -rf /var/lib/apt/lists/* \
  && useradd --create-home --uid 1000 app
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/srv/.venv/bin:$PATH"
# Dependencies first, so a code change does not install them again.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY packages packages
COPY workers workers
COPY apps/api/content_api apps/api/content_api
RUN uv sync --locked --no-dev --no-editable
USER app
