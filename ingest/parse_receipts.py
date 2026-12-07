"""Parse receipts from raw_receipts into stores, receipts, receipt_items and item_discounts.

Each receipt is handled in its own transaction. If it cannot be parsed, or its
items do not add up to the receipt total to the cent, it is not imported but
marked as quarantined in raw_receipts, together with the reason.

Run from the repository root:
    python ingest/parse_receipts.py          # only receipts with status 'new'
    python ingest/parse_receipts.py --all    # re-parse everything, e.g. after a parser fix
"""

import argparse
import os
from collections import Counter

import psycopg

from lidl_parser import Receipt, check_total, parse_receipt

DEFAULT_URL = "postgresql://postgres@localhost/receipts"


def save(conn: psycopg.Connection, receipt: Receipt) -> None:
    store = receipt.store
    # Store details may change over time (e.g. a new name); keep the latest.
    conn.execute(
        """
        INSERT INTO stores (id, name, address, postal_code, locality)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET
            name = EXCLUDED.name, address = EXCLUDED.address,
            postal_code = EXCLUDED.postal_code, locality = EXCLUDED.locality
        """,
        (store.id, store.name, store.address, store.postal_code, store.locality),
    )
    conn.execute(
        """
        INSERT INTO receipts (id, store_id, purchased_at, total, ticket_type)
        VALUES (%s, %s, %s::timestamp AT TIME ZONE 'Europe/Berlin', %s, %s)
        """,
        (receipt.id, store.id, receipt.purchased_at, receipt.total, receipt.ticket_type),
    )
    for item in receipt.items:
        item_id = conn.execute(
            """
            INSERT INTO receipt_items (
                receipt_id, line_no, kind, name, article_code, code_type, quantity,
                is_weight, unit_price, original_price, discount, deposit, tax_group
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                receipt.id, item.line_no, item.kind, item.name, item.article_code,
                item.code_type, item.quantity, item.is_weight, item.unit_price,
                item.original_price, item.discount, item.deposit, item.tax_group,
            ),
        ).fetchone()[0]
        for discount in item.discounts:
            conn.execute(
                "INSERT INTO item_discounts (item_id, description, amount) VALUES (%s, %s, %s)",
                (item_id, discount.description, discount.amount),
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse raw Lidl receipts into tables.")
    parser.add_argument("--all", action="store_true", help="re-parse all receipts, not only new ones")
    args = parser.parse_args()

    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    outcome: Counter[str] = Counter()

    with psycopg.connect(url, autocommit=True) as conn:
        where = "" if args.all else "WHERE status = 'new'"
        rows = conn.execute(f"SELECT id, payload FROM raw_receipts {where} ORDER BY id").fetchall()

        for receipt_id, payload in rows:
            with conn.transaction():
                # Start from scratch: removes an earlier import with its items and discounts.
                conn.execute("DELETE FROM receipts WHERE id = %s", (receipt_id,))
                try:
                    receipt = parse_receipt(payload)
                    error = check_total(receipt)
                except Exception as exc:  # any surprise in the data: quarantine, don't crash
                    error = f"parse error: {exc!r}"

                if error:
                    status = "quarantined"
                    print(f"Quarantined {receipt_id}: {error}")
                else:
                    status = "imported"
                    save(conn, receipt)
                conn.execute(
                    "UPDATE raw_receipts SET status = %s, error = %s WHERE id = %s",
                    (status, error, receipt_id),
                )
                outcome[status] += 1

    print(f"{len(rows)} receipts parsed: {outcome['imported']} imported, {outcome['quarantined']} quarantined.")


if __name__ == "__main__":
    main()
