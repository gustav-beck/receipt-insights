#!/bin/sh
# What the scheduled job runs: bring the schema up to date, download new
# receipts, parse them, load the product catalog. Stops at the first step that
# fails. The catalog comes last, so a mistake in the CSV can't stop new receipts.
set -e

python db/migrate.py
python ingest/lidl_export.py
python ingest/parse_receipts.py
python ingest/load_catalog.py
