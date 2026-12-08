FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    XDG_CACHE_HOME=/tmp/.cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# JavaScript runtime yt-dlp uses to solve YouTube challenges.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Rebuild with `docker compose build --no-cache` to pick up a newer yt-dlp.
RUN pip install "yt-dlp[default]" fastapi "uvicorn[standard]"

WORKDIR /app
COPY app.py .

EXPOSE 8000
# The job queue is held in memory, so there must be exactly one worker.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
