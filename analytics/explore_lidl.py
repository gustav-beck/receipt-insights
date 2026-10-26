"""Explore the raw Lidl Plus receipts in data/raw/lidl.

Run from the repository root:  python analytics/explore_lidl.py
"""

import json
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
    rows = []
    seen_ids = set()
    # Articles and discounts in receipt order, so a discount can be matched to the article before it.
    for span in soup.select("span.article, span.discount"):
        line_id = span.get("id")
        if line_id in seen_ids:
            continue
        seen_ids.add(line_id)

        if "discount" in span.get("class"):
            # The amount is only in the text, e.g. "-0,48", spread over several spans of this line.
            fragments = [s.get_text(strip=True) for s in soup.find_all("span", id=line_id)]
            amount = parse_decimal([f for f in fragments if f][-1])
            article = rows[-1]
            article["discount"] += -amount
            article["net_price"] = round(article["original_price"] - article["discount"], 2)
            continue

        unit_price = parse_decimal(span.get("data-unit-price"))
        quantity = parse_decimal(span.get("data-art-quantity", "1")) # weighted items have non-integer quantities, e.g. 0.5 (kg)
        rows.append(
            {
                "receipt_id": receipt["id"],
                "name": span.get("data-art-description"),
                "tax_group": span.get("data-tax-type"),
                "unit_price": unit_price,
                "quantity": quantity,
                "article_code": span.get("data-art-id"),
                "code_type": "lidl",
                "original_price": round(unit_price * quantity, 2),
                "discount": 0.0,
                "net_price": round(unit_price * quantity, 2),
            }
        )
    return rows


def main() -> None:
    raw = load_raw_receipts()
    receipts = receipts_table(raw)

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
