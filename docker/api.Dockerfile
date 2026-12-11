# ClaimSense API + agent. Standard library only: no pip install step.
# Build from the repo root:  docker build -f docker/api.Dockerfile -t claimsense-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/platform/api:/app/agent/src

WORKDIR /app

# Same layout as the repo, so the code's relative paths (seed data at platform/db/seed/data) still resolve.
COPY agent/src /app/agent/src
COPY platform/api /app/platform/api
COPY platform/db/seed /app/platform/db/seed

# Runtime state (API keys, audit log, recorded triage results) lives in /data, not in the image.
RUN useradd --create-home app \
 && mkdir /data \
 && chown app /data
USER app
VOLUME ["/data"]

EXPOSE 3200

# First start creates demo keys in /data (printed to the container log; dev use only).
CMD ["sh", "-c", "[ -f /data/keys.json ] || python -m claimsense_api.keys --demo --keys-file /data/keys.json; exec python -m claimsense_api --host 0.0.0.0 --port 3200 --keys-file /data/keys.json --audit-file /data/audit.jsonl --state-file /data/state.jsonl"]
