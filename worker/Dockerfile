FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg curl tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY abr_worker.py /app/abr_worker.py

ENV PYTHONUNBUFFERED=1
EXPOSE 8099

HEALTHCHECK --interval=20s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8099/health || exit 1

CMD ["python3", "/app/abr_worker.py"]
