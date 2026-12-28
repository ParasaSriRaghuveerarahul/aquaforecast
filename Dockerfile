FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 AQUA_DB=/data/aqua.db AQUA_BACKUP_DIR=/data/backups AQUA_AUTH=enforced
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY . .
RUN useradd -r -u 10001 aqua && mkdir -p /data && chown -R aqua /data /app
USER aqua
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/healthz',timeout=4)"
CMD ["sh","-c","uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
