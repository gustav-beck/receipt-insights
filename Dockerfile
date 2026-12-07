# Image for the ingest pipeline: download new Lidl Plus receipts and parse
# them into PostgreSQL. Runs as a scheduled job in the homelab cluster.
# Minor version only, so rebuilds pick up Python and Debian security fixes.
FROM python:3.12-slim-trixie

# Don't write .pyc files; print output right away so it shows up in the job's logs.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is reused as long as requirements.txt is unchanged.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY db/ db/
COPY ingest/ ingest/

# Don't run as root.
RUN useradd --create-home app
USER app

CMD ["sh", "ingest/pipeline.sh"]
