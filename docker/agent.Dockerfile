# ClaimSense agent with the Bedrock brain. Build from the repo root:
#   docker build -f docker/agent.Dockerfile -t claimsense-agent .
#
# The API image (docker/api.Dockerfile) is standard library only and has no boto3, so the Bedrock brain
# needs its own image. No AWS keys go in here: on an EC2 instance boto3 picks up the instance role.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/agent/src

WORKDIR /app

RUN pip install --no-cache-dir "boto3>=1.34"

# Same layout as the repo, so relative paths (seed data at platform/db/seed/data) still resolve.
COPY agent/src /app/agent/src
COPY agent/tools /app/agent/tools
COPY platform/db/seed /app/platform/db/seed

# The agent's own audit log (who engaged, operations, results, tokens) lives in /data, not in the image.
RUN useradd --create-home app \
 && mkdir /data \
 && chown app /data
USER app
VOLUME ["/data"]

ENTRYPOINT ["python", "-m", "claimsense_agent"]
CMD ["--help"]
