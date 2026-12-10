# One image for both parts of the project in the homelab cluster:
# - by default, the ingest pipeline (a nightly job) that downloads new Lidl
#   Plus receipts and parses them into PostgreSQL;
# - the web app, started with: uvicorn web.app:app --host 0.0.0.0 --port 8000
# Minor version only, so rebuilds pick up Python and Debian security fixes.
FROM python:3.12-slim-trixie

# Don't write .pyc files; print output right away so it shows up in the job's logs.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is reused as long as requirements.txt is unchanged.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY catalog/ catalog/
COPY db/ db/
COPY ingest/ ingest/
COPY web/ web/

# Don't run as root.
RUN useradd --create-home app
USER app

CMD ["sh", "ingest/pipeline.sh"]
