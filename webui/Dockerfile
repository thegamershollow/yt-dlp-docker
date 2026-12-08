FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
RUN pip install flask requests waitress
COPY app.py .

EXPOSE 8080
CMD ["waitress-serve", "--listen=0.0.0.0:8080", "--threads=8", "app:app"]
