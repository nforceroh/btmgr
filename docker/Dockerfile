# Build from the repo root (context must include pyproject.toml and btmgr/):
#   docker build -f docker/Dockerfile -t ghcr.io/sylvain/btmgr:0.1.0 .
FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
COPY btmgr/ ./btmgr/

RUN pip install --no-cache-dir .

# Run as non-root
RUN useradd -m appuser \
    && mkdir -p /data \
    && chown -R appuser:appuser /data
USER appuser

# Full env must come from the k8s secret:
#   DELUGE_URL, DELUGE_PASSWORD, TORRENTING_COOKIE
# Optional:
#   BTMGR_STATE_DB (default /data/btmgr.db; the k8s PVC mounts at /data)
ENTRYPOINT ["python", "-m", "btmgr.app"]
CMD ["--dry-run"]
