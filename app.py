import asyncio
import json
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal

import yt_dlp
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field


HISTORY_FILE = Path("/config/download-history.jsonl")
DOWNLOAD_DIR = Path("/downloads")
SCRATCH_DIR = Path("/scratch")
MAX_LOG_LINES = 500

history_lock = Lock()
jobs_lock = Lock()
jobs: dict[str, dict] = {}
download_queue: asyncio.Queue[str] = asyncio.Queue()


class Job(BaseModel):
    url: str = Field(min_length=1)
    mode: Literal["video", "audio"] = "video"
    quality: Literal["best", "1080", "720", "480"] = "720"
    audio_bitrate: Literal["best", "320", "256", "192", "128"] = "best"
    embed_thumbnail: bool = False
    embed_metadata: bool = False
    sponsorblock_categories: list[
        Literal[
            "sponsor",
            "selfpromo",
            "interaction",
            "intro",
            "outro",
            "preview",
            "music_offtopic",
            "filler",
        ]
    ] = Field(default_factory=list)
    remove_sponsorblock_sections: bool = False


class JobLogger:
    """Keeps a bounded log on a queued job."""

    def __init__(self, job_id: str | None):
        self.job_id = job_id

    def write(self, message: str):
        if not self.job_id:
            return
        text = message.strip()
        if not text:
            return

        with jobs_lock:
            job = jobs.get(self.job_id)
            if job is not None:
                job.setdefault("log", []).extend(text.splitlines())
                job["log"] = job["log"][-MAX_LOG_LINES:]
                job["updated_at"] = datetime.now(timezone.utc).isoformat()

    def debug(self, message: str):
        self.write(message)

    def warning(self, message: str):
        self.write(f"WARNING: {message}")

    def error(self, message: str):
        self.write(f"ERROR: {message}")


def progress_hook(job_id: str | None):
    def hook(data: dict):
        if not job_id:
            return

        status = data.get("status")
        if status == "downloading":
            message = data.get("_percent_str", "").strip()
            speed = data.get("_speed_str", "").strip()
            eta = data.get("_eta_str", "").strip()
            line = "Downloading"
            if message:
                line += f" {message}"
            if speed:
                line += f" at {speed}"
            if eta:
                line += f" (ETA {eta})"
            JobLogger(job_id).write(line)
        elif status == "finished":
            JobLogger(job_id).write("Download finished; post-processing…")

    return hook


def make_ydl_options(
    job: Job,
    *,
    download: bool,
    job_id: str | None = None,
) -> dict:
    options = {
        "quiet": True,
        "no_warnings": False,
        "noplaylist": True,
        "socket_timeout": 30,
        "outtmpl": str(SCRATCH_DIR / "%(id)s.%(ext)s"),
        "logger": JobLogger(job_id),
        "progress_hooks": [progress_hook(job_id)],
    }

    if job.mode == "audio":
        options["format"] = "bestaudio/best"
        options["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
    else:
        formats = {
            "best": "bv*+ba/b",
            "1080": "bv*[height<=1080]+ba/b[height<=1080]/b",
            "720": "bv*[height<=720]+ba/b[height<=720]/b",
            "480": "bv*[height<=480]+ba/b[height<=480]/b",
        }
        options["format"] = formats[job.quality]

        # "best" leaves the downloaded audio unchanged. Other selections
        # encode the merged video's audio track to the chosen AAC bitrate.
        if job.audio_bitrate != "best":
            options["postprocessor_args"] = {
                "merger": [
                    "-c:a",
                    "aac",
                    "-b:a",
                    f"{job.audio_bitrate}k",
                ]
            }

    if job.embed_thumbnail:
        options["writethumbnail"] = True
        options.setdefault("postprocessors", []).append(
            {"key": "EmbedThumbnail"}
        )

    if job.embed_metadata:
        options["addmetadata"] = True
        options["embedchapters"] = True

    if job.sponsorblock_categories:
        options["sponsorblock_mark"] = job.sponsorblock_categories
        if job.remove_sponsorblock_sections:
            options["sponsorblock_remove"] = job.sponsorblock_categories

    if not download:
        options["skip_download"] = True

    return options


def result_filepath(info: dict) -> str | None:
    """Find yt-dlp's final processed filepath, when available."""
    requested = info.get("requested_downloads") or []
    for item in requested:
        filepath = item.get("filepath")
        if filepath and Path(filepath).is_file():
            return filepath

    filepath = info.get("filepath")
    if filepath and Path(filepath).is_file():
        return filepath

    filename = info.get("_filename")
    if filename and Path(filename).is_file():
        return filename

    return None


def move_to_downloads(filepath: str, media_id: str | None) -> Path:
    source = Path(filepath)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

    # Keep the extension and use the media ID as the stable base name.
    base = Path(media_id or source.stem).name
    destination = DOWNLOAD_DIR / f"{base}{source.suffix}"
    counter = 1
    while destination.exists():
        destination = DOWNLOAD_DIR / f"{base}-{counter}{source.suffix}"
        counter += 1

    shutil.move(str(source), str(destination))
    return destination


def process(
    job: Job,
    download: bool,
    job_id: str | None = None,
) -> dict:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

    options = make_ydl_options(job, download=download, job_id=job_id)

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(job.url, download=download)

    filepath = result_filepath(info) if download else None
    final_path = move_to_downloads(filepath, info.get("id")) if filepath else None

    result = {
        "id": info.get("id"),
        "title": info.get("title"),
        "duration": info.get("duration"),
        "file": final_path.name if final_path else None,
    }

    if download:
        record = {
            "downloaded_at": datetime.now(timezone.utc).isoformat(),
            "url": job.url,
            "mode": job.mode,
            "quality": job.quality if job.mode == "video" else None,
            "audio_bitrate": (
                job.audio_bitrate if job.mode == "video" else None
            ),
            "file": result["file"],
            **{key: result[key] for key in ("id", "title", "duration")},
        }
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        with history_lock:
            with HISTORY_FILE.open("a", encoding="utf-8") as history:
                history.write(json.dumps(record, ensure_ascii=False) + "\n")

    return result


def queue_snapshot() -> list[dict]:
    with jobs_lock:
        return sorted(
            (dict(job) for job in jobs.values()),
            key=lambda job: job["created_at"],
        )


def update_job(job_id: str, **changes):
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id].update(changes)
            jobs[job_id]["updated_at"] = datetime.now(timezone.utc).isoformat()


async def queue_worker():
    while True:
        job_id = await download_queue.get()
        try:
            with jobs_lock:
                record = dict(jobs[job_id])

            update_job(job_id, status="processing")
            JobLogger(job_id).write("Starting download…")

            try:
                result = await run_in_threadpool(
                    process,
                    Job(**record["request"]),
                    True,
                    job_id,
                )
                JobLogger(job_id).write("Completed.")
                update_job(job_id, status="completed", result=result)
            except Exception as exc:
                JobLogger(job_id).write(f"Failed: {exc}")
                update_job(job_id, status="failed", error=str(exc))
        finally:
            download_queue.task_done()


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker = asyncio.create_task(queue_worker())
    yield
    worker.cancel()
    try:
        await worker
    except asyncio.CancelledError:
        pass


app = FastAPI(lifespan=lifespan)


@app.post("/metadata")
async def metadata(job: Job):
    try:
        return await run_in_threadpool(process, job, False)
    except yt_dlp.utils.DownloadError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/download")
async def download(job: Job):
    try:
        return await run_in_threadpool(process, job, True)
    except yt_dlp.utils.DownloadError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/queue", status_code=202)
async def enqueue(job: Job):
    job_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    with jobs_lock:
        jobs[job_id] = {
            "job_id": job_id,
            "request": job.model_dump(),
            "status": "queued",
            "created_at": now,
            "updated_at": now,
            "log": ["Queued."],
        }

    await download_queue.put(job_id)
    return {"job_id": job_id, "status": "queued"}


@app.get("/queue")
def get_queue():
    return queue_snapshot()


@app.get("/history")
def history():
    if not HISTORY_FILE.exists():
        return []

    try:
        with HISTORY_FILE.open(encoding="utf-8") as file:
            return [json.loads(line) for line in file if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not read history: {exc}",
        )


@app.get("/files/{filename}")
def serve_file(filename: str):
    # Reject path traversal and serve only direct children of /downloads.
    if Path(filename).name != filename or filename in {".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid filename")

    path = DOWNLOAD_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(path, filename=filename)
