# Hardened, non-root container for API and isolated Celery workers (Guide Section 2 & 8)
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

# Install native forensic, PDF, OCR, and magic-byte inspection tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    libmagic1 \
    libgl1 \
    libglib2.0-0 \
    poppler-utils \
    qpdf \
    exiftool \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-fas \
    && rm -rf /var/lib/apt/lists/*

# Create unprivileged user (no root execution inside worker/API containers)
RUN groupadd -r forensics && useradd -r -g forensics -m -d /home/forensics forensics

WORKDIR /app

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY config/ ./config/
COPY scripts/ ./scripts/
COPY docs/ ./docs/

RUN mkdir -p /app/data/storage && chown -R forensics:forensics /app

USER forensics

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "docforensics.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
