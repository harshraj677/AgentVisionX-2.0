# AgentVision X API. Build context: backend/
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

# OCR engine for scanned documents and images (English; add tesseract-ocr-<lang> packages for other OCR_LANGUAGES).
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# pytest is test-only; keep it out of the runtime image.
RUN grep -v '^pytest' requirements.txt > requirements.runtime.txt && pip install -r requirements.runtime.txt

COPY app ./app
# data/ must exist and belong to appuser, so a new named volume mounted there is writable.
RUN useradd --system --uid 10001 --no-create-home appuser && mkdir -p /srv/data && chown -R appuser /srv
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3   CMD python -c "import os,sys,urllib.request as u; h=(os.environ.get('ALLOWED_HOSTS') or 'localhost').split(',')[0].strip(); r=u.Request('http://127.0.0.1:8000/health', headers={'Host': h}); sys.exit(0 if u.urlopen(r, timeout=4).status==200 else 1)"

# One worker: the rate limiter and the model-availability tracker are in-process. --proxy-headers makes the client IP the
# one Caddy saw; only the compose network (Caddy) can reach this port, so trusting forwarded headers from it is safe.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header", "--ws-max-size", "4096"]
