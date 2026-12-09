"""Web app to look at the receipts in the database.

Run from the repository root:  uvicorn web.app:app --reload
then open http://localhost:8000
"""

import os
from decimal import Decimal
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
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


# Makes {{ value | euro }} available in templates.
templates.env.filters["euro"] = euro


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
    }
    return templates.TemplateResponse(
        request,
        "overview.html",
        {"summary": summary, "saved": saved, "months": months, "chart": chart},
    )
