# The gate service. Build from this folder:  docker build -t opengate .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# The service never needs to write to its own files, so it runs as a user that cannot.
RUN useradd --system --uid 10001 --no-create-home opengate
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api.py gate.py store.py pg_store.py ./
USER 10001
EXPOSE 8000

# 503 from /healthz makes urlopen raise, so the container shows as unhealthy while its database is away.
HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]

CMD ["uvicorn", "--factory", "api:from_environment", "--host", "0.0.0.0", "--port", "8000"]
