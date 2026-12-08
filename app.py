from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal
import json

import yt_dlp
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

app = FastAPI()

HISTORY_FILE = Path("/config/download-history.jsonl")
history_lock = Lock()

class Job(BaseModel):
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

@app.get("/history")
def history():
    if not HISTORY_FILE.exists():
        return []

    try:
        with HISTORY_FILE.open(encoding="utf-8") as file:
            return [
                json.loads(line)
                for line in file
                if line.strip()
            ]
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not read history: {exc}",
        )
