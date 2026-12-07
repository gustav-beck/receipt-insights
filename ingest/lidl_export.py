"""Download new Lidl Plus receipts into raw_receipts, exactly as the API returns them.

Receipts already in the table are skipped, so repeated runs only download what
is new. Parsing is a separate step (parse_receipts.py).

The refresh token is read from the lidl_credentials table. If that is still
empty, it is taken from LIDL_REFRESH_TOKEN or, on a developer machine, from
iLidl's config file (written by lidl_login.py). Whenever Lidl hands out a new
token, it is saved back to lidl_credentials.

Run from the repository root:  python ingest/lidl_export.py
"""

import argparse
import os
import time

import psycopg
from ilidl.client import TICKETS_API, LidlClient
from ilidl.config import Config
from psycopg.types.json import Jsonb

DEFAULT_URL = "postgresql://postgres@localhost/receipts"
COUNTRY = os.environ.get("LIDL_COUNTRY", "DE")
LANGUAGE = os.environ.get("LIDL_LANGUAGE", "de")


def load_refresh_token(conn: psycopg.Connection) -> str:
    row = conn.execute("SELECT refresh_token FROM lidl_credentials").fetchone()
    if row:
        return row[0]
    # First run: take the token from outside and keep it in the database from now on.
    token = os.environ.get("LIDL_REFRESH_TOKEN") or Config().refresh_token
    if not token:
        raise SystemExit("No Lidl refresh token. Run ingest/lidl_login.py first.")
    save_refresh_token(conn, token)
    return token


def save_refresh_token(conn: psycopg.Connection, token: str) -> None:
    conn.execute(
        """
        INSERT INTO lidl_credentials (refresh_token) VALUES (%s)
        ON CONFLICT (id) DO UPDATE SET refresh_token = EXCLUDED.refresh_token, updated_at = now()
        """,
        (token,),
    )


def list_ticket_ids(client: LidlClient, delay: float) -> list[str]:
    """Return the IDs of all receipts on the account, newest first."""
    url = f"{TICKETS_API}/v2/{COUNTRY}/tickets"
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
    parser = argparse.ArgumentParser(description="Download new Lidl Plus receipts into the database.")
    parser.add_argument("--limit", type=int, help="download at most this many new receipts")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds between requests")
    args = parser.parse_args()

    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    # autocommit: every downloaded receipt is stored right away, so an
    # interrupted run keeps what it already has.
    with psycopg.connect(url, autocommit=True) as conn:
        token = load_refresh_token(conn)
        with LidlClient(token, COUNTRY, LANGUAGE) as client:
            try:
                ids = list_ticket_ids(client, args.delay)
                known = {row[0] for row in conn.execute("SELECT id FROM raw_receipts")}
                missing = [i for i in ids if i not in known]
                if args.limit is not None:
                    missing = missing[: args.limit]
                print(f"{len(ids)} receipts on Lidl Plus, {len(missing)} to download.")

                for n, ticket_id in enumerate(missing, start=1):
                    time.sleep(args.delay)
                    data = client._get(f"{TICKETS_API}/v3/{COUNTRY}/tickets/{ticket_id}")
                    conn.execute(
                        "INSERT INTO raw_receipts (id, payload) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                        (ticket_id, Jsonb(data)),
                    )
                    print(f"[{n}/{len(missing)}] {ticket_id}")
            finally:
                # Lidl may hand out a new refresh token when renewing; keep the newest one.
                if client._refresh_token != token:
                    save_refresh_token(conn, client._refresh_token)
                    print("Saved new refresh token.")


if __name__ == "__main__":
    main()
