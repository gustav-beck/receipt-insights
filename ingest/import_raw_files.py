"""Load receipts saved as JSON files into raw_receipts.

Used for receipts downloaded as files before the database existed
(data/raw/lidl, the default) and for the demo receipts (demo/receipts).
Receipts that are already in the table are skipped, so running it again is harmless.

Run from the repository root:
    python ingest/import_raw_files.py                  # data/raw/lidl
    python ingest/import_raw_files.py demo/receipts    # any other folder
"""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

RAW_DIR = Path("data/raw/lidl")
DEFAULT_URL = "postgresql://postgres@localhost/receipts"


def main() -> None:
    parser = argparse.ArgumentParser(description="Load receipt JSON files into raw_receipts.")
    parser.add_argument("folder", nargs="?", type=Path, default=RAW_DIR,
                        help=f"folder with one JSON file per receipt (default: {RAW_DIR})")
    args = parser.parse_args()

    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    paths = sorted(args.folder.glob("*.json"))
    inserted = 0

    with psycopg.connect(url) as conn:
        for path in paths:
            payload = json.loads(path.read_text(encoding="utf-8"))
            # The file's modification time is when it was downloaded.
            fetched_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            cursor = conn.execute(
                """
                INSERT INTO raw_receipts (id, payload, fetched_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (payload["id"], Jsonb(payload), fetched_at),
            )
            inserted += cursor.rowcount  # 1 if inserted, 0 if it already existed

    print(f"{inserted} of {len(paths)} receipts inserted, {len(paths) - inserted} were already there.")


if __name__ == "__main__":
    main()
