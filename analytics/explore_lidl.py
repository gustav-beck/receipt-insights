"""Explore the raw Lidl Plus receipts in data/raw/lidl.

Run from the repository root:  python analytics/explore_lidl.py
"""

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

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
