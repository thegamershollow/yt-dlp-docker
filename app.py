import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal

import yt_dlp
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool


HISTORY_FILE = Path("/config/download-history.jsonl")
history_lock = Lock()

jobs: dict[str, dict] = {}
jobs_lock = Lock()
download_queue: asyncio.Queue[str] = asyncio.Queue()


class Job(__import__("pydantic").BaseModel):
    url: str
    mode: Literal["video", "audio"] = "video"
    quality: Literal["best", "1080", "720", "480"] = "720"


def process(job: Job, download: bool):
    options = {
        "quiet": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "outtmpl": "/downloads/%(id)s.%(ext)s",
    }

    if job.mode == "audio":
        options["format"] = "bestaudio/best"
        options["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    else:
        formats = {
            "best": "bv*+ba/b",
            "1080": "bv*[height<=1080]+ba/b[height<=1080]/b",
            "720": "bv*[height<=720]+ba/b[height<=720]/b",
            "480": "bv*[height<=480]+ba/b[height<=480]/b",
        }
        options["format"] = formats[job.quality]

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(job.url, download=download)

        requested_downloads = info.get("requested_downloads") or []
        filepath = (
            requested_downloads[0].get("filepath")
            if requested_downloads
            else None
        )
        filepath = filepath or info.get("_filename")

        result = {
            "id": info.get("id"),
            "title": info.get("title"),
            "duration": info.get("duration"),
            "file": filepath if download else None,
        }

        if download:
            record = {
                "downloaded_at": datetime.now(timezone.utc).isoformat(),
                "url": job.url,
                "mode": job.mode,
                "quality": job.quality if job.mode == "video" else None,
                **result,
            }
            HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
            with history_lock:
                with HISTORY_FILE.open("a", encoding="utf-8") as history:
                    history.write(json.dumps(record, ensure_ascii=False) + "\n")

        return result


def queue_snapshot():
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

            try:
                result = await run_in_threadpool(
                    process,
                    Job(**record["request"]),
                    True,
                )
                update_job(job_id, status="completed", result=result)
            except Exception as exc:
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
