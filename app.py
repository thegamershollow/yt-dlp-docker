from datetime import datetime, timezone
from pathlib import Path
import json
import threading

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
import yt_dlp

app = FastAPI()
history_lock = threading.Lock()
HISTORY_FILE = Path("/config/download-history.jsonl")

class Job(BaseModel):
    url: str

OPTIONS = {
    "quiet": True,
    "noplaylist": True,
    "socket_timeout": 30,
    "outtmpl": "/downloads/%(id)s.%(ext)s",
    "format": "bv*[height<=720]+ba/b[height<=720]/b",
}

def process(url: str, download: bool):
    with yt_dlp.YoutubeDL(OPTIONS) as ydl:
        info = ydl.extract_info(url, download=download)
        downloads = info.get("requested_downloads") or []
        filepath = downloads[0].get("filepath") if downloads else None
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
                "url": url,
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
        return await run_in_threadpool(process, job.url, False)
    except yt_dlp.utils.DownloadError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

@app.post("/download")
async def download(job: Job):
    try:
        return await run_in_threadpool(process, job.url, True)
    except yt_dlp.utils.DownloadError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

@app.get("/history")
def history():
    if not HISTORY_FILE.exists():
        return []

    try:
        with HISTORY_FILE.open(encoding="utf-8") as file:
            return [json.loads(line) for line in file if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not read history: {exc}")
