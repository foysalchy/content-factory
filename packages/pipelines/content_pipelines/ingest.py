"""Runs once for every upload: prove the file is intact, read its metadata, take a poster."""

import hashlib
import json
import subprocess
import time
import uuid
from functools import lru_cache

from content_core.models import Job, MediaAsset, Source, Upload, UploadPart, WorkflowRun
from content_core.workflow import Pipeline, StepDef, registry
from sqlalchemy import select
from sqlalchemy.orm import Session

from .base import Step, StepContext, StepError, StepResult


def _source_status(session: Session, run: WorkflowRun) -> None:
    source = session.get(Source, run.source_id)
    if source:
        source.status = {"completed": "ready", "failed": "failed", "cancelled": "failed"}.get(
            run.status, "processing"
        )


INGEST = registry.add(
    Pipeline(
        key="ingest",
        version=1,
        steps=(
            StepDef("verify_original", "media"),
            StepDef("probe_media", "media", ("verify_original",)),
            StepDef("poster_frame", "media", ("probe_media",)),
        ),
        on_status=_source_status,
    )
)


@lru_cache
def tool_version(tool: str) -> str:
    out = subprocess.run([tool, "-version"], capture_output=True, text=True, check=True).stdout
    return f"{tool} {out.split()[2]}"


def run_tool(ctx: StepContext, args: list[str], timeout: float) -> bytes:
    """Run a command, stopping it when the job is cancelled."""
    out, err = ctx.workdir / "stdout", ctx.workdir / "stderr"
    with out.open("wb") as o, err.open("wb") as e:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=o, stderr=e)
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                ctx.check()
                if time.monotonic() > deadline:
                    raise StepError("tool_timeout", f"{args[0]} took too long.", retry=True)
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    log = err.read_text(errors="replace")
    if proc.returncode:
        # Signed URLs give access to the file, so they must not end up in logs.
        raise subprocess.CalledProcessError(proc.returncode, args[0], stderr=_redact(ctx, log))
    return out.read_bytes()


def _redact(ctx: StepContext, log: str) -> str:
    return "\n".join(
        line if "X-Amz-" not in line else "[line with a signed URL removed]"
        for line in log.splitlines()
    )


def _original(ctx: StepContext) -> tuple[Source, MediaAsset]:
    with ctx.session() as session:
        source = session.get(Source, ctx.source_id)
        if not source:
            raise StepError("source_missing", "The video was deleted.")
        return source, session.get(MediaAsset, source.original_asset_id)


def verify_original(ctx: StepContext) -> StepResult:
    _, asset = _original(ctx)
    with ctx.session() as session:
        upload = session.scalar(select(Upload).where(Upload.source_id == ctx.source_id))
        expected = (
            dict(
                session.execute(
                    select(UploadPart.part_no, UploadPart.sha256).where(
                        UploadPart.upload_id == upload.id
                    )
                ).all()
            )
            if upload
            else {}
        )
    part_bytes = upload.part_bytes if upload else asset.bytes
    whole, part = hashlib.sha256(), hashlib.sha256()
    done, part_no, left = 0, 1, part_bytes
    checked = 0

    def close_part() -> None:
        nonlocal checked
        if want := expected.get(part_no):
            if part.hexdigest() != want:
                raise StepError(
                    "hash_mismatch",
                    "The stored file is different from the file on your computer. "
                    "Delete this video and upload it again.",
                )
            checked += 1

    for chunk in ctx.storage.stream(asset.storage_key):
        whole.update(chunk)
        done += len(chunk)
        view = memoryview(chunk)
        while view:
            piece = view[:left]
            part.update(piece)
            left -= len(piece)
            view = view[len(piece) :]
            if left == 0:
                close_part()
                part, part_no, left = hashlib.sha256(), part_no + 1, part_bytes
        ctx.progress(100 * done / asset.bytes)
    if left != part_bytes:
        close_part()
    if done != asset.bytes:
        raise StepError("size_mismatch", "The stored file is incomplete.", retry=True)
    digest = whole.hexdigest()

    def apply(session: Session, _job: Job) -> None:
        row = session.get(MediaAsset, asset.id)
        row.sha256, row.immutable = digest, True

    return StepResult({"sha256": digest, "bytes": done, "parts_checked": checked}, "sha256", apply)


def _fps(stream: dict) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        top, _, bottom = stream.get(key, "").partition("/")
        if top.isdigit() and bottom.isdigit() and int(top) and int(bottom):
            return round(int(top) / int(bottom), 3)
    return None


def _track(stream: dict) -> dict:
    tags = stream.get("tags", {})
    language = tags.get("language")
    return {
        "index": stream["index"],
        "codec": stream.get("codec_name"),
        "language": None if language == "und" else language,
        "title": tags.get("title"),
        "channels": stream.get("channels"),
    }


def parse_probe(data: dict) -> dict:
    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    duration = float(data.get("format", {}).get("duration") or (video or {}).get("duration") or 0)
    if not video or not video.get("width") or duration <= 0:
        raise StepError("unsupported_media", "No playable video was found in this file.")
    width, height = video["width"], video["height"]
    rotation = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d), 0)
    if abs(int(rotation)) % 180 == 90:
        width, height = height, width
    return {
        "duration_ms": round(duration * 1000),
        "width": width,
        "height": height,
        "fps": _fps(video),
        "container": data["format"].get("format_name"),
        "video_codec": video.get("codec_name"),
        "audio": [_track(s) for s in streams if s.get("codec_type") == "audio"],
        "subtitles": [_track(s) for s in streams if s.get("codec_type") == "subtitle"],
    }


def probe_media(ctx: StepContext) -> StepResult:
    _, asset = _original(ctx)
    url = ctx.storage.url(asset.storage_key, public=False)
    try:
        raw = run_tool(
            ctx,
            ["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", url],
            300,
        )
    except subprocess.CalledProcessError as exc:
        # The file was fully read by the previous step, so a read error here is the file itself.
        raise StepError(
            "unsupported_media", "This file is damaged or is not a video.", log=exc.stderr
        ) from exc
    info = parse_probe(json.loads(raw))

    def apply(session: Session, job: Job) -> None:
        source = session.get(Source, job.source_id)
        source.duration_ms, source.width = info["duration_ms"], info["width"]
        source.height, source.fps = info["height"], info["fps"]
        source.media_info = {k: info[k] for k in ("container", "video_codec", "audio", "subtitles")}
        if not source.language:
            source.language = next((a["language"] for a in info["audio"] if a["language"]), None)

    return StepResult(info, tool_version("ffprobe"), apply)


def poster_frame(ctx: StepContext) -> StepResult:
    source, asset = _original(ctx)
    url = ctx.storage.url(asset.storage_key, public=False)
    out = ctx.workdir / "poster.jpg"
    at_ms = (source.duration_ms or 0) // 10
    try:
        run_tool(
            ctx,
            # The thumbnail filter picks the most typical of 60 frames, which avoids black ones.
            ["ffmpeg", "-v", "error", "-y", "-ss", f"{at_ms / 1000:.3f}", "-i", url]
            + ["-vf", "thumbnail=60,scale=640:-2", "-frames:v", "1", "-q:v", "4", str(out)],
            600,
        )
    except subprocess.CalledProcessError as exc:
        raise StepError(
            "poster_failed", "A preview image could not be made.", log=exc.stderr, retry=True
        ) from exc
    if not out.exists():
        raise StepError("poster_failed", "The video has no frames to show.")
    data = out.read_bytes()
    asset_id = uuid.uuid4()
    key = f"{ctx.org_id}/posters/{asset_id}.jpg"
    ctx.storage.put(key, data, "image/jpeg")

    def apply(session: Session, job: Job) -> None:
        session.add(
            MediaAsset(
                id=asset_id,
                org_id=ctx.org_id,
                kind="poster",
                storage_key=key,
                filename="poster.jpg",
                mime="image/jpeg",
                bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                parent_asset_id=asset.id,
            )
        )
        session.flush()
        session.get(Source, job.source_id).poster_asset_id = asset_id
        job.output_asset_id = asset_id

    return StepResult({"at_ms": at_ms}, tool_version("ffmpeg"), apply)


STEPS: dict[str, Step] = {
    "verify_original": verify_original,
    "probe_media": probe_media,
    "poster_frame": poster_frame,
}
