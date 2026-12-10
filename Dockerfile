# OStudy API (FastAPI). Built by docker-compose.yml with Qdrant and the interface.
FROM python:3.11-slim

# ffmpeg: Whisper (/transcribe). libgl1 + libglib2.0-0: OpenCV (OCR of scanned pages).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Models (embedding, reranker, Whisper) are downloaded once into a volume
    HF_HOME=/home/app/.cache/huggingface \
    XDG_CACHE_HOME=/home/app/.cache \
    LOG_FORMAT=json

WORKDIR /app

# torch for the CPU only: the default wheel brings CUDA (several GB) for nothing
RUN pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu

# Dependencies first: this layer stays cached while requirements.txt does not change
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY backend ./backend
COPY src ./src

# Not root. data/ and credentials/ are mounted from the host (see docker-compose.yml).
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/data /app/credentials /home/app/.cache \
    && chown -R app:app /app /home/app
USER app

EXPOSE 8000

# /health answers once the API runs (the models may still be loading for a minute)
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
