# content-factory

Turns movies and anime you have permission to use into short videos. It runs on your own computer.

**Phase 1 (this version):** accounts and roles, projects, seasons and episodes, permission records, large uploads that resume, original file checks, a background job queue, worker monitoring and a dashboard. Scene analysis and clip making come in Phase 2, where Claude will choose the scenes.

## Start on Windows

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and open it.
2. Download this repository as a ZIP and extract it.
3. Open the extracted folder, the one that contains `compose.yaml`. Right-click an empty place and choose **Open in Terminal**.
4. Run these two commands, one after the other:

   ```
   docker compose -f setup.yaml run --rm setup
   docker compose up -d --build --wait
   ```

   The first one asks where videos should be kept. The second takes several minutes the first time.
5. Open <http://localhost:3000> and create your account.

`start.cmd` does the same with a double-click. Windows Smart App Control blocks it when it comes from a downloaded ZIP. The commands above work without turning that protection off.

The first account becomes the owner. After that, new people are added in Settings.

On Linux or macOS, run `./start.sh`. To keep videos in another folder, set `STORAGE_DIR` in `.env` before the first upload.

Content Factory starts again with Docker Desktop. To stop it, run `docker compose stop`. To update it, download the new version keep your `.env` file, and run the second command again.

## Good to know

- Pages and files are only reachable from this computer.
- `.env` holds the passwords of the database and storage. Keep a copy. Without it the data cannot be opened.
- Uploading makes a copy. Your own file stays where it is.
- If videos are kept in Docker's own storage, the free space shown is that of Docker's virtual disk, which can be larger than what your real drive has left.
- There is no automatic backup yet. This saves the database:
  `docker compose exec db pg_dump -U cf_owner -Fc -f /tmp/db.dump content_factory` and then `docker compose cp db:/tmp/db.dump .`
  Copy the video folder as well, while Content Factory is stopped.

## How it is built

| Folder | Contents |
|---|---|
| `apps/web` | Next.js interface |
| `apps/api` | FastAPI backend, and its tests |
| `packages/core` | Database models, migrations, storage, permission rules, workflow engine |
| `packages/pipelines` | Pipelines and their steps |
| `workers` | Celery worker, and the dispatcher that feeds it |
| `infra/docker` | Dockerfiles |

PostgreSQL holds the state of every job. Celery and Redis only carry job ids, so a restart loses nothing. A worker sends a heartbeat while it works. If the heartbeat stops for 45 seconds, the job goes back to the queue, and a late result from the old worker is refused.

Each organization's rows are separated by PostgreSQL row-level security. The API's normal queries use a role that cannot bypass it.

To add a pipeline, register a `Pipeline` in `packages/pipelines` and add its step functions to `STEPS`.

## Development

You need Python 3.13, [uv](https://docs.astral.sh/uv/), Node 22, FFmpeg and Docker.

```sh
docker run -d --name cf-db -p 5432:5432 -e POSTGRES_USER=cf_owner -e POSTGRES_PASSWORD=cf_owner -e POSTGRES_DB=content_factory postgres:17-alpine
docker run -d --name cf-redis -p 6379:6379 redis:8-alpine
docker run -d --name cf-storage -p 8333:8333 -e AWS_ACCESS_KEY_ID=content-factory -e AWS_SECRET_ACCESS_KEY=content-factory-secret chrislusf/seaweedfs:4.59 server -dir=/data -s3 -volume.max=0 -master.volumeSizeLimitMB=1024 -master.electionTimeout=1s

uv sync
uv run python -m content_core.bootstrap
uv run uvicorn content_api.main:app --reload                    # API reference: http://localhost:8000/api/v1/docs
uv run celery -A content_workers.worker worker -Q media
uv run python -m content_workers.dispatcher
cd apps/web && npm install && npm run dev
```

Checks: `uv run ruff check .`, `uv run pytest`, and in `apps/web` `npm run lint`, `npm run typecheck`, `npm test`.

After changing the models: `uv run alembic revision --autogenerate -m "what changed"`. A new table with customer data also needs a row-level security policy, as in the first migration.
