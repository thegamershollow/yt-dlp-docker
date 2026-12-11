"""yt-dlp queue API.

Endpoints
  GET  /health            liveness probe
  POST /metadata          look up a URL without downloading
  POST /download          synchronous download (long request; prefer /queue)
  POST /queue             enqueue a download
  GET  /queue             job summaries (no logs)
  GET  /queue/{job_id}    one job, including its console log
  GET  /history           recent completed downloads (newest first)
  GET  /settings          saved default options
  PUT  /settings          save default options
  GET  /files/{path}      fetch a finished file from the downloads directory

Playlists are detected automatically: a playlist or channel URL downloads
every video into its own folder, while a video URL (even one that carries a
"&list=..." parameter) downloads just that video.

The queue lives in memory and is processed by a single worker, so this must
run with exactly one uvicorn worker process.
"""

import asyncio
import json
import os
import shutil
import tempfile
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal

import yt_dlp
from fastapi import FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from yt_dlp.postprocessor import PostProcessor
from yt_dlp.utils import YoutubeDLError, format_bytes, sanitize_filename

HISTORY_FILE = Path(os.getenv("HISTORY_FILE", "/config/download-history.jsonl"))
SETTINGS_FILE = Path(os.getenv("SETTINGS_FILE", "/config/settings.json"))
DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR", "/downloads"))
SCRATCH_DIR = Path(os.getenv("SCRATCH_DIR", "/scratch"))

CONCURRENT_FRAGMENTS = int(os.getenv("CONCURRENT_FRAGMENTS", "4"))
# Safety cap for playlists and channels; 0 means no limit.
PLAYLIST_MAX_ITEMS = int(os.getenv("PLAYLIST_MAX_ITEMS", "0"))
MAX_LOG_LINES = 500
MAX_FINISHED_JOBS = 50

history_lock = Lock()
settings_lock = Lock()
jobs_lock = Lock()
jobs: dict[str, dict] = {}
download_queue: asyncio.Queue[str] = asyncio.Queue()


# --------------------------------------------------------------------------
# Request model
# --------------------------------------------------------------------------

Category = Literal[
    "sponsor", "selfpromo", "interaction", "intro",
    "outro", "preview", "music_offtopic", "filler",
]


class Options(BaseModel):
    """Everything except the URL; these are the settings the UI remembers."""

    mode: Literal["video", "audio"] = "video"
    quality: Literal["best", "1080", "720", "480"] = "720"
    # video: "best" keeps the source audio, anything else re-encodes to AAC.
    # audio: "best" means the 192 kbps default, anything else is the MP3 rate.
    audio_bitrate: Literal["best", "320", "256", "192", "128"] = "best"
    embed_thumbnail: bool = False
    embed_metadata: bool = False
    sponsorblock_categories: list[Category] = Field(default_factory=list)
    remove_sponsorblock_sections: bool = False
    @field_validator("sponsorblock_categories")
    @classmethod
    def unique_categories(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class Job(Options):
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def http_urls_only(cls, value: str) -> str:
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return value


class DownloadFailed(RuntimeError):
    """Raised when yt-dlp finishes but no usable output file exists."""


# --------------------------------------------------------------------------
# Job state
# --------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def update_job(job_id: str | None, **changes) -> None:
    if not job_id:
        return
    with jobs_lock:
        job = jobs.get(job_id)
        if job is not None:
            job.update(changes)
            job["updated_at"] = now_iso()


def append_log(job_id: str | None, message: str) -> None:
    if not job_id:
        return
    lines = [line for line in message.strip().splitlines() if line.strip()]
    if not lines:
        return
    with jobs_lock:
        job = jobs.get(job_id)
        if job is not None:
            job["log"].extend(lines)
            job["updated_at"] = now_iso()


def summarize_job(job: dict) -> dict:
    """A job without its log, safe to return from the polled /queue list."""
    return {key: value for key, value in job.items() if key != "log"}


def prune_finished_jobs() -> None:
    """Drop the oldest finished jobs so memory and responses stay bounded."""
    finished = sorted(
        (j for j in jobs.values() if j["status"] in ("completed", "failed")),
        key=lambda j: j["created_at"],
    )
    for job in finished[: max(0, len(finished) - MAX_FINISHED_JOBS)]:
        jobs.pop(job["job_id"], None)


class JobLogger:
    """yt-dlp logger that feeds a job's console log."""

    def __init__(self, job_id: str | None):
        self.job_id = job_id
        self.errors: list[str] = []  # kept even for jobs without a log

    def debug(self, message: str):
        append_log(self.job_id, message)

    info = debug

    def warning(self, message: str):
        append_log(self.job_id, f"WARNING: {message}")

    def error(self, message: str):
        message = message.removeprefix("ERROR: ").strip()
        self.errors.append(message)
        append_log(self.job_id, f"ERROR: {message}")


def progress_hook(job_id: str | None):
    last_update = 0.0
    logged_bucket: dict[str, int] = {}

    def hook(data: dict):
        nonlocal last_update
        if not job_id:
            return

        name = Path(data.get("filename") or "").name
        info = data.get("info_dict") or {}
        position = ""
        if info.get("playlist_index") and (
            info.get("n_entries") or info.get("playlist_count")
        ):
            total = info.get("n_entries") or info.get("playlist_count")
            position = f"[{info['playlist_index']}/{total}] "
        status = data.get("status")

        if status == "downloading":
            now = time.monotonic()
            if now - last_update < 0.5:
                return
            last_update = now

            done = data.get("downloaded_bytes") or 0
            size = data.get("total_bytes") or data.get("total_bytes_estimate")
            percent = done / size * 100 if size else None

            text = position + "Downloading " + (
                f"{percent:.1f}%" if percent is not None else format_bytes(done)
            )
            if data.get("speed"):
                text += f" at {format_bytes(data['speed'])}/s"
            if data.get("eta") is not None:
                text += f" (ETA {int(data['eta'])}s)"
            # Live progress goes on the job, not in the log, so the log is
            # not flooded with hundreds of near-identical lines.
            update_job(job_id, progress=text)

            if percent is not None:
                bucket = int(percent // 10)
                if logged_bucket.get(name) != bucket:
                    logged_bucket[name] = bucket
                    append_log(job_id, f"{position}{name}: {bucket * 10}%")
        elif status == "finished":
            update_job(job_id, progress=position + "Post-processing…")
            append_log(job_id, f"{position}{name}: download finished")

    return hook


# --------------------------------------------------------------------------
# yt-dlp options and processing
# --------------------------------------------------------------------------

VIDEO_FORMATS = {
    "best": "bv*+ba/b",
    "1080": "bv*[height<=1080]+ba/b[height<=1080]/b",
    "720": "bv*[height<=720]+ba/b[height<=720]/b",
    "480": "bv*[height<=480]+ba/b[height<=480]/b",
}


def make_ydl_options(
    job: Job,
    *,
    download: bool,
    job_id: str | None = None,
    workdir: Path | None = None,
) -> dict:
    options: dict = {
        "quiet": True,
        "noprogress": True,
        "no_warnings": False,
        # A video URL that also names a playlist ("watch?v=..&list=..") means
        # that one video. A playlist/channel URL is still expanded in full.
        "noplaylist": True,
        "socket_timeout": 30,
        "color": "no_color",
        "logger": JobLogger(job_id),
    }

    if PLAYLIST_MAX_ITEMS > 0:
        options["playlistend"] = PLAYLIST_MAX_ITEMS

    if not download:
        # Metadata lookups need no format selection or post-processing, and
        # must not fail just because a format is unavailable.
        options["skip_download"] = True
        options["ignore_no_formats_error"] = True
        options["extract_flat"] = "in_playlist"  # list entries, don't resolve
        return options

    # One unavailable video must not abort the rest of a playlist.
    options["ignoreerrors"] = "only_download"

    assert workdir is not None
    options["outtmpl"] = str(workdir / "%(id)s.%(ext)s")
    options["progress_hooks"] = [progress_hook(job_id)]
    options["concurrent_fragment_downloads"] = CONCURRENT_FRAGMENTS

    postprocessors: list[dict] = []

    if job.mode == "audio":
        options["format"] = "bestaudio/best"
        postprocessors.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": (
                    "192" if job.audio_bitrate == "best" else job.audio_bitrate
                ),
            }
        )
    else:
        options["format"] = VIDEO_FORMATS[job.quality]
        if job.audio_bitrate != "best":
            # Re-encode the audio while yt-dlp merges the separate video and
            # audio streams. AAC is only valid in MP4/MKV (not WebM), so the
            # merge container is pinned to MP4. A source that is already one
            # combined file is never merged, so this has no effect on it.
            options["merge_output_format"] = "mp4"
            options["postprocessor_args"] = {
                "merger": ["-c:a", "aac", "-b:a", f"{job.audio_bitrate}k"]
            }

    # The CLI-only keys (addmetadata, embedchapters, sponsorblock_*) are
    # ignored by the Python API, so build the postprocessors the CLI would.
    # Order matters: SponsorBlock -> ModifyChapters -> metadata -> thumbnail.
    if job.sponsorblock_categories:
        categories = set(job.sponsorblock_categories)
        postprocessors.append(
            {
                "key": "SponsorBlock",
                "categories": categories,
                "api": "https://sponsor.ajay.app",
                "when": "after_filter",
            }
        )
        postprocessors.append(
            {
                "key": "ModifyChapters",
                "remove_chapters_patterns": [],
                "remove_sponsor_segments": (
                    categories if job.remove_sponsorblock_sections else set()
                ),
                "remove_ranges": [],
                "sponsorblock_chapter_title": "[SponsorBlock]: %(category_names)l",
                "force_keyframes": False,
            }
        )

    if job.embed_metadata or job.sponsorblock_categories:
        postprocessors.append(
            {
                "key": "FFmpegMetadata",
                "add_metadata": job.embed_metadata,
                "add_chapters": True,
                "add_infojson": None,
            }
        )

    if job.embed_thumbnail:
        options["writethumbnail"] = True
        postprocessors.append(
            {"key": "EmbedThumbnail", "already_have_thumbnail": False}
        )

    if postprocessors:
        options["postprocessors"] = postprocessors
    return options


def first_entry(info: dict) -> dict:
    """Return the first video when yt-dlp hands back a playlist wrapper."""
    if info.get("_type") == "playlist":
        entries = [entry for entry in (info.get("entries") or []) if entry]
        if not entries:
            raise DownloadFailed("The URL did not resolve to any media")
        return entries[0]
    return info


def safe_name(value: str, limit: int = 150) -> str:
    name = sanitize_filename(str(value), restricted=False)[:limit].strip(" .")
    return Path(name).name or "untitled"


def move_to_downloads(source: Path, info: dict, job: Job) -> str:
    """Move a finished file into /downloads; return its path relative to it.

    Single video:  VIDEO_TITLE [VIDEO_ID].ext
    Playlist:      PLAYLIST/VIDEO_NUM VIDEO_TITLE [VIDEO_ID].ext
    """
    media_id = safe_name(info.get("id") or source.stem, 80)
    title = info.get("title")
    base = f"{safe_name(title)} [{media_id}]" if title else media_id

    folder = DOWNLOAD_DIR
    if info.get("playlist_id") and info.get("playlist_index"):
        folder = DOWNLOAD_DIR / safe_name(
            info.get("playlist_title") or info["playlist_id"], 100
        )
        index = info["playlist_index"]
        total = info.get("n_entries") or info.get("playlist_count") or index
        base = f"{int(index):0{len(str(total))}d} {base}"

    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / f"{base}{source.suffix}"
    counter = 1
    while destination.exists():
        destination = folder / f"{base}-{counter}{source.suffix}"
        counter += 1

    shutil.move(str(source), str(destination))
    return destination.relative_to(DOWNLOAD_DIR).as_posix()


def record_history(job: Job, entry: dict) -> None:
    record = {
        "downloaded_at": now_iso(),
        "url": job.url,
        "mode": job.mode,
        "quality": job.quality if job.mode == "video" else None,
        "audio_bitrate": job.audio_bitrate,
        "embed_thumbnail": job.embed_thumbnail,
        "embed_metadata": job.embed_metadata,
        "sponsorblock_categories": job.sponsorblock_categories,
        "remove_sponsorblock_sections": job.remove_sponsorblock_sections,
        "playlist_title": entry.get("playlist_title"),
        **{
            key: entry.get(key)
            for key in ("id", "title", "duration", "uploader", "file")
        },
    }
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with history_lock:
        with HISTORY_FILE.open("a", encoding="utf-8") as history:
            history.write(json.dumps(record, ensure_ascii=False) + "\n")


def summarize_info(info: dict, file: str | None) -> dict:
    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader"),
        "thumbnail": info.get("thumbnail"),
        "webpage_url": info.get("webpage_url"),
        "playlist_title": info.get("playlist_title"),
        "file": file,
    }


class StoreFile(PostProcessor):
    """Moves every finished video out of scratch the moment it is ready.

    That keeps scratch from filling up on big playlists, and means videos
    that already finished survive a failure later in the playlist.
    """

    def __init__(self, downloader, job: Job):
        super().__init__(downloader)
        self.job = job
        self.stored: list[dict] = []

    def run(self, info):
        filepath = info.get("filepath")
        if not (filepath and Path(filepath).is_file()):
            for item in info.get("requested_downloads") or []:
                candidate = item.get("filepath")
                if candidate and Path(candidate).is_file():
                    filepath = candidate
                    break
        if not (filepath and Path(filepath).is_file()):
            self.report_warning("No output file found for this video")
            return [], info

        entry = summarize_info(info, move_to_downloads(Path(filepath), info, self.job))
        self.stored.append(entry)
        record_history(self.job, entry)
        return [], info


def process_metadata(job: Job) -> dict:
    with yt_dlp.YoutubeDL(make_ydl_options(job, download=False)) as ydl:
        info = ydl.extract_info(job.url, download=False)
    if not info:
        raise DownloadFailed("yt-dlp returned no information for this URL")

    if info.get("_type") == "playlist":
        entries = [entry for entry in (info.get("entries") or []) if entry]
        return {
            "playlist": True,
            "id": info.get("id"),
            "title": info.get("title"),
            "uploader": info.get("uploader") or info.get("channel"),
            "webpage_url": info.get("webpage_url"),
            "count": info.get("playlist_count") or len(entries),
            "entries": [e.get("title") or e.get("url") for e in entries[:10]],
        }
    return {"playlist": False, **summarize_info(first_entry(info), None)}


def process(job: Job, download: bool, job_id: str | None = None) -> dict:
    """Blocking work; always called through run_in_threadpool."""
    if not download:
        return process_metadata(job)

    # A private directory per job keeps concurrent jobs from colliding and
    # lets us delete every leftover (.part, thumbnails, ...) in one go.
    workdir = SCRATCH_DIR / (job_id or uuid.uuid4().hex)
    workdir.mkdir(parents=True, exist_ok=True)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    try:
        options = make_ydl_options(
            job, download=True, job_id=job_id, workdir=workdir
        )
        with yt_dlp.YoutubeDL(options) as ydl:
            store = StoreFile(ydl, job)
            ydl.add_post_processor(store, when="after_video")
            info = ydl.extract_info(job.url, download=True)

        stored = store.stored
        if not stored:
            errors = options["logger"].errors
            raise DownloadFailed(
                "; ".join(errors[-3:])
                or "Download finished but no output file was produced"
            )

        files = [entry["file"] for entry in stored]
        if info and info.get("_type") == "playlist":
            entries = [entry for entry in (info.get("entries") or [])]
            total = info.get("playlist_count") or len(entries) or len(stored)
            if PLAYLIST_MAX_ITEMS > 0:
                total = min(total, PLAYLIST_MAX_ITEMS)  # the rest were never tried
            if len(stored) < total:
                append_log(
                    job_id,
                    f"{total - len(stored)} of {total} videos could not be downloaded",
                )
            return {
                "playlist": True,
                "id": info.get("id"),
                "title": info.get("title"),
                "uploader": info.get("uploader") or info.get("channel"),
                "webpage_url": info.get("webpage_url"),
                "count": total,
                "downloaded": len(stored),
                "failed": max(0, total - len(stored)),
                "file": None,
                "files": files,
            }
        return {"playlist": False, **stored[0], "files": files}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# --------------------------------------------------------------------------
# Queue worker
# --------------------------------------------------------------------------

async def queue_worker():
    while True:
        job_id = await download_queue.get()
        try:
            with jobs_lock:
                record = jobs.get(job_id)
                request = dict(record["request"]) if record else None
            if request is None:
                continue

            update_job(job_id, status="processing")
            append_log(job_id, "Starting download…")
            try:
                result = await run_in_threadpool(
                    process, Job(**request), True, job_id
                )
            except Exception as exc:  # noqa: BLE001 - report any failure
                append_log(job_id, f"Failed: {exc}")
                update_job(job_id, status="failed", error=str(exc), progress=None)
            else:
                append_log(job_id, "Completed.")
                update_job(job_id, status="completed", result=result, progress=None)
        finally:
            download_queue.task_done()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Nothing can be running yet, so leftovers are from a crashed container.
    if SCRATCH_DIR.is_dir():
        for leftover in SCRATCH_DIR.iterdir():
            if leftover.is_dir():
                shutil.rmtree(leftover, ignore_errors=True)

    worker = asyncio.create_task(queue_worker())
    try:
        yield
    finally:
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass


app = FastAPI(title="yt-dlp API", lifespan=lifespan)


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/metadata")
async def metadata(job: Job):
    try:
        return await run_in_threadpool(process, job, False)
    except (YoutubeDLError, DownloadFailed) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/download")
async def download(job: Job):
    try:
        return await run_in_threadpool(process, job, True)
    except (YoutubeDLError, DownloadFailed) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/queue", status_code=202)
async def enqueue(job: Job):
    job_id = uuid.uuid4().hex
    now = now_iso()

    with jobs_lock:
        jobs[job_id] = {
            "job_id": job_id,
            "request": job.model_dump(),
            "status": "queued",
            "created_at": now,
            "updated_at": now,
            "progress": None,
            "log": deque(["Queued."], maxlen=MAX_LOG_LINES),
        }
        prune_finished_jobs()

    await download_queue.put(job_id)
    return {"job_id": job_id, "status": "queued"}


@app.get("/queue")
def get_queue():
    with jobs_lock:
        return sorted(
            (summarize_job(job) for job in jobs.values()),
            key=lambda job: job["created_at"],
        )


@app.get("/queue/{job_id}")
def get_job(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Unknown job")
        return {**summarize_job(job), "log": list(job["log"])}


def read_saved_settings() -> Options | None:
    try:
        return Options.model_validate_json(SETTINGS_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return None  # missing or corrupt: behave as if nothing was saved


@app.get("/settings")
def get_settings():
    """The saved default options, or the built-in defaults if none saved."""
    with settings_lock:
        saved = read_saved_settings()
    return {
        "saved": saved is not None,
        "options": (saved or Options()).model_dump(),
    }


@app.put("/settings")
def put_settings(options: Options):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with settings_lock:
        # Write to a temp file and rename, so a crash can't leave half a file.
        fd, tmp = tempfile.mkstemp(
            dir=SETTINGS_FILE.parent, prefix=".settings-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(options.model_dump_json(indent=2))
            os.chmod(tmp, 0o644)  # mkstemp creates 0600
            os.replace(tmp, SETTINGS_FILE)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    return {"saved": True, "options": options.model_dump()}


@app.get("/history")
def history(limit: int = Query(100, ge=1, le=1000)):
    """The most recent downloads, newest first."""
    if not HISTORY_FILE.exists():
        return []

    try:
        with history_lock:
            with HISTORY_FILE.open(encoding="utf-8") as file:
                tail = deque(file, maxlen=limit)
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read history: {exc}"
        )

    records = []
    for line in reversed(tail):
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # skip a corrupt line instead of failing everything
    return records


@app.get("/files/{filename:path}")
def serve_file(filename: str):
    # Serve only files that really live inside the downloads directory
    # (playlist videos sit in a subfolder, so the path may contain "/").
    root = DOWNLOAD_DIR.resolve()
    path = (root / filename).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path, filename=path.name)
