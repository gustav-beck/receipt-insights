#!/bin/sh
# What the scheduled job runs: bring the schema up to date, download new
# receipts, parse them. Stops at the first step that fails.
set -e

python db/migrate.py
python ingest/lidl_export.py
python ingest/parse_receipts.py
