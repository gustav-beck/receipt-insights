"""Load catalog/products.csv into categories, product_groups, products and product_names.

The CSV file is the source of truth: every run replaces the whole content of
these tables. If the file contradicts itself (e.g. one product in two groups),
nothing is changed and the reasons are printed.

Run from the repository root:  python ingest/load_catalog.py
"""

import csv
import os
import sys
from collections import defaultdict
from pathlib import Path

import psycopg

DEFAULT_URL = "postgresql://postgres@localhost/receipts"
CATALOG = Path(__file__).parent.parent / "catalog" / "products.csv"
COLUMNS = ["receipt_name", "product", "group", "category"]


def read_catalog(path: Path) -> list[dict]:
    """The CSV rows as dicts, e.g. {"receipt_name": "Zucchini", "product": ..., ...}."""
    # utf-8-sig also reads files saved by Excel, which start with an invisible marker (BOM).
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def check(rows: list[dict]) -> list[str]:
    """Return everything that is wrong with the rows; an empty list means all good."""
    errors = []
    seen = set()
    # Which lines put a product in which group, e.g. {"Zucchini": {"Zucchini": [12, 13]}},
    # and the same for groups in categories.
    product_groups: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    group_categories: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for line_no, row in enumerate(rows, start=2):  # line 1 is the header
        # A missing column comes back as None, an empty one as "".
        if not all(row.get(column) for column in COLUMNS):
            errors.append(f"line {line_no}: every column needs a value")
            continue
        name, product, group, category = (row[column] for column in COLUMNS)
        if name in seen:
            errors.append(f"line {line_no}: {name!r} is listed twice")
        seen.add(name)
        product_groups[product][group].append(line_no)
        group_categories[group][category].append(line_no)

    errors += conflicts("product", "groups", product_groups)
    errors += conflicts("group", "categories", group_categories)
    return errors


def conflicts(kind: str, parents: str, assignments: dict[str, dict[str, list[int]]]) -> list[str]:
    """One message per product (or group) that was put in more than one place.

    The rarest choice comes first, as it is most likely the typo:
    group 'Nudeln' is in 2 categories: 'Alkohol' (line 7), 'Nudeln & Reis' (lines 374, 375, ...)
    """
    messages = []
    for name, choices in assignments.items():
        if len(choices) > 1:
            parts = [
                f"{choice!r} (line{'s' if len(lines) > 1 else ''} {', '.join(map(str, lines))})"
                for choice, lines in sorted(choices.items(), key=lambda c: len(c[1]))
            ]
            messages.append(f"{kind} {name!r} is in {len(choices)} {parents}: {', '.join(parts)}")
    return messages


def main() -> None:
    rows = read_catalog(CATALOG)
    errors = check(rows)
    if errors:
        print(f"{CATALOG} has errors, catalog not loaded:")
        print("\n".join(errors))
        sys.exit(1)

    categories = sorted({r["category"] for r in rows})
    groups = sorted({(r["group"], r["category"]) for r in rows})
    products = sorted({(r["product"], r["group"]) for r in rows})
    names = [(r["receipt_name"], r["product"]) for r in rows]

    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    # One transaction: the web app keeps seeing the old catalog until the new one
    # is complete. DELETE instead of TRUNCATE for the same reason: TRUNCATE would
    # lock the tables and make page loads wait.
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        # Children before parents, because of the foreign keys.
        for table in ["product_names", "products", "product_groups", "categories"]:
            cur.execute(f"DELETE FROM {table}")
        cur.executemany("INSERT INTO categories (name) VALUES (%s)", [(c,) for c in categories])
        cur.executemany("INSERT INTO product_groups (name, category) VALUES (%s, %s)", groups)
        cur.executemany("INSERT INTO products (name, product_group) VALUES (%s, %s)", products)
        cur.executemany("INSERT INTO product_names (receipt_name, product) VALUES (%s, %s)", names)

        unsorted = cur.execute(
            """
            SELECT count(DISTINCT i.name)
            FROM receipt_items i
            LEFT JOIN product_names n ON n.receipt_name = i.name
            WHERE i.kind = 'article' AND n.receipt_name IS NULL
            """
        ).fetchone()[0]

    print(f"Catalog loaded: {len(names)} receipt names, {len(products)} products, "
          f"{len(groups)} groups, {len(categories)} categories.")
    print(f"{unsorted} receipt names are not in the catalog yet.")


if __name__ == "__main__":
    main()
