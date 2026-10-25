"""Download raw Lidl Plus receipts as JSON, one file per receipt.

Receipts are stored exactly as the API returns them, so parsing can be redone
later without asking Lidl again. Files that already exist are skipped, which
makes repeated runs cheap: only new receipts are downloaded.
"""

import argparse
import json
import time
from pathlib import Path

from ilidl.client import TICKETS_API, LidlClient
from ilidl.config import Config

DEFAULT_OUT_DIR = Path("data/raw/lidl")


def list_ticket_ids(client: LidlClient, country: str, delay: float) -> list[str]:
    """Return the IDs of all receipts on the account, newest first."""
    url = f"{TICKETS_API}/v2/{country}/tickets"
    ids: list[str] = []
    page = 1
    while True:
        data = client._get(f"{url}?pageNumber={page}&onlyFavorite=False")
        ids.extend(ticket["id"] for ticket in data["tickets"])
        if not data["tickets"] or len(ids) >= data["totalCount"]:
            return ids
        page += 1
        time.sleep(delay)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download raw Lidl Plus receipts.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--limit", type=int, help="download at most this many new receipts")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds between requests")
    args = parser.parse_args()

    config = Config()
    if not config.refresh_token:
        raise SystemExit("Not logged in. Run ingest/lidl_login.py first.")
    args.out.mkdir(parents=True, exist_ok=True)

    with LidlClient(config.refresh_token, config.country, config.language) as client:
        try:
            ids = list_ticket_ids(client, config.country, args.delay)
            missing = [i for i in ids if not (args.out / f"{i}.json").exists()]
            if args.limit is not None:
                missing = missing[: args.limit]
            print(f"{len(ids)} receipts on Lidl Plus, {len(missing)} to download.")

            for n, ticket_id in enumerate(missing, start=1):
                time.sleep(args.delay)
                data = client._get(f"{TICKETS_API}/v3/{config.country}/tickets/{ticket_id}")
                path = args.out / f"{ticket_id}.json"
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"[{n}/{len(missing)}] {path.name}")
        finally:
            # Lidl may hand out a new refresh token when renewing; keep the newest one.
            if client._refresh_token != config.refresh_token:
                config.refresh_token = client._refresh_token
                config.save()


if __name__ == "__main__":
    main()
