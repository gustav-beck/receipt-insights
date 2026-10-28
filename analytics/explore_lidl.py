"""Explore the raw Lidl Plus receipts in data/raw/lidl.

Run from the repository root:  python analytics/explore_lidl.py
"""

import json
import re
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from bs4 import BeautifulSoup

RAW_DIR = Path("data/raw/lidl")


def load_raw_receipts() -> list[dict]:
    """Read every receipt file as it was downloaded from Lidl."""
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(RAW_DIR.glob("*.json"))]


def receipts_table(raw: list[dict]) -> pd.DataFrame:
    """One row per receipt, using only the plain JSON fields (no HTML yet)."""
    rows = [
        {
            "id": r["id"],
            "date": pd.Timestamp(r["date"]),
            "total": r["totalAmount"],
            "store_id": r["store"]["id"],
            "store_name": r["store"]["name"],
            "ticket_type": r["ticketType"],
            "coupons_used": len(r["couponsUsed"]),
            "offers_used": len(r.get("offersUsed", [])),
        }
        for r in raw
    ]
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def parse_decimal(text: str) -> float:
    """Lidl writes numbers German-style: '1,99' -> 1.99."""
    return float(text.replace(",", "."))


def items_from_native(receipt: dict) -> list[dict]:
    """Line items of an old NATIVE receipt (2022 to early 2023)."""
    rows = []
    for line in receipt["itemsLine"]:
        discount = sum(parse_decimal(d["amount"]) for d in line["discounts"] or [])
        original_price = parse_decimal(line["originalAmount"])
        rows.append(
            {
                "receipt_id": receipt["id"],
                "name": line["name"],
                "unit_price": parse_decimal(line["currentUnitPrice"]),
                "quantity": parse_decimal(line["quantity"]),
                "is_weight": bool(line["isWeight"]),
                "original_price": original_price,
                "tax_group": line["taxGroupName"],
                "article_code": line["codeInput"],
                "code_type": "plu" if len(line["codeInput"]) == 5 else "ean",
                "discount": discount,
                "net_price": original_price - discount,
                "deposit": parse_decimal(line["deposit"]["amount"]) if line["deposit"] else 0.0,
            }
        ) 
    return rows


def items_from_html(receipt: dict) -> list[dict]:
    """Line items of an HTML receipt (from 2023)."""
    soup = BeautifulSoup(receipt["htmlPrintedReceipt"], "html.parser")
    # Each printed line is split over several spans that share one id; group them in receipt order.
    lines: dict[str, list] = {}
    for span in soup.find_all("span", id=re.compile(r"^purchase_list_line_")):
        lines.setdefault(span["id"], []).append(span)

    rows = []
    for spans in lines.values():
        first = spans[0]
        classes = {c for s in spans for c in s.get("class", [])}
        fragments = [t for t in (s.get_text(strip=True) for s in spans) if t]

        if "article" in classes:
            previous = rows[-1] if rows else None
            # Weighed items get a second line ("0,930 kg x 1,99 EUR/kg") with the same data-*
            # attributes. Unlike a real line, it does not end with the tax letter.
            if (
                previous
                and previous["article_code"] == first.get("data-art-id")
                and fragments[-1] != first.get("data-tax-type")
            ):
                previous["is_weight"] = True
                continue

            unit_price = parse_decimal(first.get("data-unit-price"))
            quantity = parse_decimal(first.get("data-art-quantity", "1"))  # weighed items: kg, e.g. 0,93
            rows.append(
                {
                    "receipt_id": receipt["id"],
                    "name": first.get("data-art-description"),
                    "tax_group": first.get("data-tax-type"),
                    "unit_price": unit_price,
                    "quantity": quantity,
                    "is_weight": False,
                    "article_code": first.get("data-art-id"),
                    "code_type": "lidl",
                    "original_price": round(unit_price * quantity, 2),
                    "discount": 0.0,
                    "net_price": round(unit_price * quantity, 2),
                    "deposit": 0.0,
                }
            )

        elif "discount" in classes or fragments[0] == "Preisvorteil":
            # Belongs to the article before it. The amount is the last text fragment, e.g. "-0,48".
            article = rows[-1]
            article["discount"] -= parse_decimal(fragments[-1])
            article["net_price"] = round(article["original_price"] - article["discount"], 2)

        elif fragments[0] == "Pfandrückgabe":
            # Returned bottles ("Pfandrückgabe -0,75 B"): a line of its own, not tied to an article.
            rows.append(
                {
                    "receipt_id": receipt["id"],
                    "name": "Pfandrückgabe",
                    "tax_group": fragments[-1],
                    "unit_price": None,
                    "quantity": None,
                    "is_weight": False,
                    "article_code": None,
                    "code_type": None,
                    "original_price": 0.0,
                    "discount": 0.0,
                    "net_price": 0.0,
                    "deposit": parse_decimal(fragments[1]),
                }
            )

        # Anything else is skipped: the "EUR" header line and the "-3 x 0,25" detail line
        # below a deposit return.
    return rows


def items_table(raw: list[dict]) -> pd.DataFrame:
    """One row per line item, from both receipt formats."""
    parsers = {"NATIVE": items_from_native, "HTML": items_from_html}
    return pd.DataFrame([row for r in raw for row in parsers[r["ticketType"]](r)])


def check_totals(receipts: pd.DataFrame, items: pd.DataFrame) -> None:
    """Print every receipt whose line items do not add up to the receipt total."""
    paid = (items["net_price"] + items["deposit"]).groupby(items["receipt_id"]).sum().rename("paid")
    compared = receipts.merge(paid, left_on="id", right_index=True, how="left")
    compared["difference"] = compared["total"] - compared["paid"].fillna(0)

    # Half a cent of tolerance for float rounding; a real error is at least one cent.
    mismatches = compared[compared["difference"].abs() > 0.005]
    if mismatches.empty:
        print(f"All {len(receipts)} receipts match.")
    else:
        print(f"{len(mismatches)} of {len(receipts)} receipts do not match:")
        print(mismatches[["id", "date", "ticket_type", "total", "paid", "difference"]].to_string(index=False))


def main() -> None:
    raw = load_raw_receipts()
    receipts = receipts_table(raw)
    items = items_table(raw)
    check_totals(receipts, items)

    print(f"{len(receipts)} receipts from {receipts.date.min():%Y-%m-%d} to {receipts.date.max():%Y-%m-%d}")
    print(f"Total spent: {receipts.total.sum():.2f} EUR, average per receipt: {receipts.total.mean():.2f} EUR")
    print("\nReceipts per store:")
    print(receipts.groupby("store_name").size().sort_values(ascending=False).to_string())
    print("\nTicket types:", receipts.ticket_type.value_counts().to_dict())

    monthly = receipts.set_index("date").total.resample("MS").sum()
    ax = monthly.plot(kind="bar", figsize=(12, 4), title="Lidl spending per month")
    ax.set_xticklabels([d.strftime("%Y-%m") for d in monthly.index], rotation=90)
    ax.set_xlabel("")
    ax.set_ylabel("EUR")
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
