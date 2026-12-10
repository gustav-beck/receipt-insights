"""Web app to look at the receipts in the database.

Run from the repository root:  uvicorn web.app:app --reload
then open http://localhost:8000
"""

import os
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Literal
from urllib.parse import quote

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from psycopg.rows import dict_row

DEFAULT_URL = "postgresql://postgres@localhost/receipts"
WEB_DIR = Path(__file__).parent

app = FastAPI(title="receipt-insights")
# Files in web/static/ are served as they are, e.g. /static/style.css.
app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
templates = Jinja2Templates(directory=WEB_DIR / "templates")


def euro(value: Decimal) -> str:
    """Format money German-style: 1234.5 -> '1.234,50 €'."""
    return f"{value:,.2f} €".replace(",", "_").replace(".", ",").replace("_", ".")


MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni",
          "Juli", "August", "September", "Oktober", "November", "Dezember"]
WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def month_name(value: date) -> str:
    """German month and year: 2026-12-01 -> 'Dezember 2026'."""
    return f"{MONTHS[value.month - 1]} {value.year}"


def weekday(value: date) -> str:
    """Short German weekday: 2026-12-07 -> 'Mo'."""
    return WEEKDAYS[value.weekday()]


def slug(value: str) -> str:
    """A name as a jump target in a URL: 'Obst & Gemüse' -> 'obst-gemüse'."""
    return re.sub(r"\W+", "-", value.lower()).strip("-")


# Makes {{ value | euro }} etc. available in templates.
templates.env.filters["euro"] = euro
templates.env.filters["month_name"] = month_name
templates.env.filters["weekday"] = weekday
templates.env.filters["slug"] = slug


def query(sql: str, params: tuple = ()) -> list[dict]:
    """Run a query and return its rows as dicts, e.g. [{"month": ..., "spent": ...}]."""
    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    with psycopg.connect(url, row_factory=dict_row) as conn:
        return conn.execute(sql, params).fetchall()


@app.get("/", response_class=HTMLResponse)
def overview(request: Request):
    """The start page: key figures and spending per month."""
    summary = query(
        """
        SELECT count(*) AS receipts,
               coalesce(sum(total), 0) AS spent,
               min(purchased_at) AS first,
               max(purchased_at) AS last
        FROM receipts
        """
    )[0]
    saved = query("SELECT coalesce(sum(amount), 0) AS saved FROM item_discounts")[0]["saved"]
    months = query(
        """
        SELECT date_trunc('month', purchased_at AT TIME ZONE 'Europe/Berlin')::date AS month,
               count(*) AS receipts,
               sum(total) AS spent
        FROM receipts
        GROUP BY 1
        ORDER BY 1 DESC
        """
    )
    # The chart reads left to right, so oldest month first. Chart.js needs plain
    # numbers (JSON has no Decimal), hence float.
    chart = {
        "labels": [m["month"].strftime("%m/%y") for m in reversed(months)],
        "values": [float(m["spent"]) for m in reversed(months)],
        # Which month a bar is, so clicking it can jump to that month's receipts.
        "months": [m["month"].strftime("%Y-%m") for m in reversed(months)],
    }
    return templates.TemplateResponse(
        request,
        "overview.html",
        {"summary": summary, "saved": saved, "months": months, "chart": chart},
    )


@app.get("/receipts", response_class=HTMLResponse)
def receipts(request: Request):
    """Every shopping trip, newest first, grouped by month."""
    rows = query(
        """
        SELECT r.id,
               r.purchased_at AT TIME ZONE 'Europe/Berlin' AS purchased_at,
               r.total,
               s.name AS store,
               -- Not "items": in templates r.items would be the dict method, not this value.
               count(i.id) FILTER (WHERE i.kind = 'article') AS articles,
               coalesce(sum(i.discount), 0) AS saved
        FROM receipts r
        JOIN stores s ON s.id = r.store_id
        -- LEFT JOIN keeps a receipt even if it had no items (e.g. only a deposit return).
        LEFT JOIN receipt_items i ON i.receipt_id = r.id
        GROUP BY r.id, s.name
        ORDER BY r.purchased_at DESC
        """
    )
    # The rows are sorted by date, so groupby can cut them into months in one pass:
    # [{"month": 2026-12-01, "receipts": [...], "spent": ...}, {"month": 2026-11-01, ...}]
    months = []
    for month, group in groupby(rows, key=lambda r: r["purchased_at"].date().replace(day=1)):
        group = list(group)
        months.append({"month": month, "receipts": group, "spent": sum(r["total"] for r in group)})
    return templates.TemplateResponse(
        request, "receipts.html", {"months": months, "count": len(rows)}
    )


@app.get("/receipts/{receipt_id}", response_class=HTMLResponse)
def receipt(request: Request, receipt_id: str):
    """One receipt, line by line like the paper one."""
    found = query(
        """
        SELECT r.id,
               r.purchased_at AT TIME ZONE 'Europe/Berlin' AS purchased_at,
               r.total,
               s.name AS store, s.address, s.postal_code, s.locality
        FROM receipts r
        JOIN stores s ON s.id = r.store_id
        WHERE r.id = %s
        """,
        (receipt_id,),
    )
    if not found:
        raise HTTPException(status_code=404, detail=f"Unknown receipt: {receipt_id}")

    items = query(
        """
        SELECT i.id, i.kind, i.name, i.quantity, i.is_weight, i.unit_price, i.original_price,
               i.discount, i.deposit,
               -- The catalog product, for the link; unsorted names are their own product.
               coalesce(n.product, i.name) AS product
        FROM receipt_items i
        LEFT JOIN product_names n ON n.receipt_name = i.name
        WHERE i.receipt_id = %s
        ORDER BY i.line_no
        """,
        (receipt_id,),
    )
    discounts = query(
        """
        SELECT d.item_id, d.description, d.amount
        FROM item_discounts d
        JOIN receipt_items i ON i.id = d.item_id
        WHERE i.receipt_id = %s
        ORDER BY d.id
        """,
        (receipt_id,),
    )
    # Hang each discount under its item, so the template can print it right below.
    for item in items:
        item["discounts"] = [d for d in discounts if d["item_id"] == item["id"]]

    summary = {
        "articles": sum(1 for i in items if i["kind"] == "article"),
        "saved": sum(i["discount"] for i in items),
    }
    return templates.TemplateResponse(
        request, "receipt.html", {"receipt": found[0], "items": items, "summary": summary}
    )


# Allowed sort orders. The SQL comes from this fixed list, never from the URL itself,
# so nobody can sneak their own SQL into the query.
PRODUCT_ORDER = {
    "count": "receipts DESC, spent DESC",
    "spent": "spent DESC, receipts DESC",
}


@app.get("/categories", response_class=HTMLResponse)
def categories(request: Request):
    """Money spent per category, and the groups inside each category."""
    groups = query(
        """
        SELECT category, product_group AS name,
               count(DISTINCT product) AS products,
               sum(net_price) AS spent
        FROM product_items
        GROUP BY category, product_group
        ORDER BY spent DESC
        """
    )
    # Collect the groups under their category, biggest spending first:
    # [{"name": "Obst & Gemüse", "spent": ..., "groups": [...]}, ...]
    by_category = defaultdict(list)
    for g in groups:
        by_category[g["category"]].append(g)
    cats = [
        {"name": name, "groups": gs, "spent": sum(g["spent"] for g in gs)}
        for name, gs in by_category.items()
    ]
    cats.sort(key=lambda c: c["spent"], reverse=True)
    chart = {"labels": [c["name"] for c in cats], "values": [float(c["spent"]) for c in cats]}
    return templates.TemplateResponse(
        request,
        "categories.html",
        {"categories": cats, "total": sum(c["spent"] for c in cats), "chart": chart},
    )


# More lines than this in one chart can't be told apart by colour.
MAX_LINES = 8


@app.get("/groups/{name:path}", response_class=HTMLResponse)
def group(request: Request, name: str):
    """One group, e.g. all pesto: its products side by side, and their prices over time."""
    purchases = query(
        """
        SELECT i.product, i.category, i.receipt_id, i.is_weight, i.unit_price, i.net_price,
               r.purchased_at
        FROM product_items i
        JOIN receipts r ON r.id = i.receipt_id
        WHERE i.product_group = %s
        ORDER BY r.purchased_at
        """,
        (name,),
    )
    if not purchases:
        raise HTTPException(status_code=404, detail=f"Unknown group: {name}")

    # One row per product for the table. Purchases are sorted by date, so the
    # last one seen is the latest price.
    products: dict[str, dict] = {}
    for p in purchases:
        row = products.setdefault(p["product"], {"name": p["product"], "receipts": set(), "spent": Decimal(0)})
        row["receipts"].add(p["receipt_id"])
        row["spent"] += p["net_price"]
        row["last_bought"] = p["purchased_at"]
        row["last_price"] = p["unit_price"]
        row["unit"] = "kg" if p["is_weight"] else "Stück"
    for row in products.values():
        row["receipts"] = len(row["receipts"])
    table = sorted(products.values(), key=lambda r: (-r["receipts"], r["name"]))

    # One chart per unit: a price per kg and a price per piece can't share an axis.
    # Each chart shows the most bought products, one line each.
    charts = []
    for is_weight, unit in ((True, "kg"), (False, "Stück")):
        points = [p for p in purchases if p["is_weight"] == is_weight]
        if not points:
            continue
        counts = Counter(p["product"] for p in points)
        shown = [product for product, _ in counts.most_common(MAX_LINES)]
        series = [
            {
                "label": product,
                "data": [
                    {"x": p["purchased_at"].date().isoformat(), "y": float(p["unit_price"])}
                    for p in points
                    if p["product"] == product
                ],
            }
            for product in shown
        ]
        charts.append({"unit": unit, "series": series, "hidden": len(counts) - len(shown)})

    summary = {
        "products": len(products),
        "count": len(purchases),
        "spent": sum(p["net_price"] for p in purchases),
    }
    return templates.TemplateResponse(
        request,
        "group.html",
        {
            "name": name,
            "category": purchases[0]["category"],
            "summary": summary,
            "products": table,
            "charts": charts,
        },
    )


@app.get("/products", response_class=HTMLResponse)
def products(request: Request, sort: Literal["count", "spent"] = "count", q: str = ""):
    """All products (capped at 1000), optionally only those whose name contains q."""
    q = q.strip()
    # ILIKE ignores upper/lower case; "%" matches anything, so "%pesto%" finds
    # every name containing "pesto". An empty search becomes "%%" = everything.
    pattern = f"%{q}%"
    rows = query(
        f"""
        SELECT i.product AS name,
               i.product_group,
               count(DISTINCT i.receipt_id) AS receipts,
               sum(i.net_price) AS spent,
               max(r.purchased_at) AS last_bought
        FROM product_items i
        JOIN receipts r ON r.id = i.receipt_id
        GROUP BY i.product, i.product_group
        -- Match the product or any of its names on the receipts, so "Brokkoli" and
        -- "Broccoli" both find it. HAVING filters after grouping, so the figures
        -- still count every purchase of the product, not just the matching names.
        HAVING i.product ILIKE %s OR bool_or(i.name ILIKE %s)
        ORDER BY {PRODUCT_ORDER[sort]}, i.product
        LIMIT 1000
        """,
        (pattern, pattern),
    )
    context = {"products": rows, "sort": sort, "q": q}
    # HTMX marks its requests with this header. It only needs the results to swap
    # into the page, a normal visit gets the whole page.
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(request, "_product_results.html", context)
    return templates.TemplateResponse(request, "products.html", context)


# ":path" lets the name contain a "/", which one product name does.
@app.get("/products/{name:path}", response_class=HTMLResponse)
def product(request: Request, name: str):
    """One product: every purchase, and how its price changed over time."""
    purchases = query(
        """
        SELECT r.id AS receipt_id, r.purchased_at, i.name AS receipt_name, i.quantity,
               i.is_weight, i.unit_price, i.discount, i.net_price, s.name AS store,
               i.product_group, i.category
        FROM product_items i
        JOIN receipts r ON r.id = i.receipt_id
        JOIN stores s ON s.id = r.store_id
        WHERE i.product = %s
        ORDER BY r.purchased_at
        """,
        (name,),
    )
    if not purchases:
        # Links to a name on the receipt (e.g. from before the catalog existed)
        # lead to the product that name belongs to.
        found = query("SELECT product FROM product_names WHERE receipt_name = %s", (name,))
        if found:
            return RedirectResponse(f"/products/{quote(found[0]['product'])}")
        raise HTTPException(status_code=404, detail=f"Unknown product: {name}")

    # A few products were sold both by weight and by piece. Prices only compare
    # within one unit, so the price figures use the unit of the latest purchase.
    is_weight = purchases[-1]["is_weight"]
    priced = [p for p in purchases if p["is_weight"] == is_weight]
    first, last = priced[0], priced[-1]
    summary = {
        "count": len(purchases),
        "spent": sum(p["net_price"] for p in purchases),
        "first_price": first["unit_price"],
        "last_price": last["unit_price"],
        "change": (last["unit_price"] / first["unit_price"] - 1) * 100,
        "unit": "kg" if is_weight else "Stück",
        "mixed_units": len(priced) < len(purchases),
    }
    # Points as {x: date, y: price}, so the chart can space them by real time.
    # Regular price per piece or kg, and what was actually paid per piece or kg.
    chart = {
        "regular": [
            {"x": p["purchased_at"].date().isoformat(), "y": float(p["unit_price"])}
            for p in priced
        ],
        "paid": [
            {"x": p["purchased_at"].date().isoformat(), "y": float(p["net_price"] / p["quantity"])}
            for p in priced
        ],
    }
    return templates.TemplateResponse(
        request,
        "product.html",
        {
            "name": name,
            "group": purchases[0]["product_group"],
            "category": purchases[0]["category"],
            # The different names this product had on receipts, e.g. after Lidl renamed it.
            "receipt_names": sorted({p["receipt_name"] for p in purchases}),
            "summary": summary,
            "purchases": purchases,
            "chart": chart,
        },
    )
