# BluuConvert API — FastAPI + headless LibreOffice + Tesseract.
#
# The image bundles the two system tools the converters need, so the
# production container can do Office -> PDF and OCR with no external
# services (no Postgres/Redis/Gotenberg — jobs live in SQLite, files
# on local disk; see docker-compose.yml). Build from the repo root:
#   docker build -f apps/api/Dockerfile -t bluuconvert-api .
FROM python:3.12-slim

# tesseract-ocr (OCR) + libreoffice (Office -> PDF) + curl (healthcheck).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr libreoffice curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY apps/api/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# The app resolves everything from the project root (apps/, services/,
# packages/, workers/), so copy the whole repo — see .dockerignore for
# the exclusions (.git, venvs, caches, runtime data).
COPY . .

ENV PYTHONUNBUFFERED=1

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=10 \
    CMD curl -f http://localhost:8000/api/v1/health || exit 1
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
