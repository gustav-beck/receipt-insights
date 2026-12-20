# receipt-insights

[![tests](https://github.com/gustav-beck/receipt-insights/actions/workflows/tests.yml/badge.svg)](https://github.com/gustav-beck/receipt-insights/actions/workflows/tests.yml)

Imports Lidl Plus receipts into PostgreSQL and shows what was bought, what it cost
and how prices change over time. A personal project: it runs on my own receipts as a
nightly job and a small web app in my [homelab](https://github.com/gustav-beck/homelab)
Kubernetes cluster.

![Overview page with monthly spending](docs/images/overview.png)

## Features

- Downloads new receipts every night through the unofficial Lidl Plus app API, using the [iLidl](https://pypi.org/project/ilidl/) library
- Parses both receipt formats Lidl has used: JSON until early 2023, printed HTML since
- Checks that every receipt adds up to the cent; receipts that don't are quarantined, not imported
- Hand-made catalog maps receipt names to products, groups and categories, so a renamed article stays one product
- Web app: spending per month and category, every receipt, price history per product and per product group, live search
- Works on the phone; the UI is in German

## Try the demo

```
docker compose up --build
```

Then open http://localhost:8000. The demo shows a year of made-up receipts from
[demo/receipts](demo/receipts), loaded through the same import, parser and checks
as real ones. Real receipts are never part of this repository.

## Screenshots

| | |
|---|---|
| ![Price history of one product: regular price as a line, offers as dots below](docs/images/product.png) | ![Price history of all pasta products in one chart](docs/images/group.png) |
| Price history of a product: regular price, and what was paid with offers and coupons | All products of a group in one chart |
| ![Spending per category](docs/images/categories.png) | ![One receipt with its discounts](docs/images/receipt.png) |
| Spending per category | One receipt with its discounts |

## How it works

```mermaid
flowchart LR
    api[Lidl Plus API] -->|lidl_export.py| raw[(raw_receipts)]
    raw -->|parse_receipts.py| tables[(receipts, items, discounts)]
    csv[catalog/products.csv] -->|load_catalog.py| catalog[(catalog)]
    tables --> web[web app]
    catalog --> web
```

1. `ingest/lidl_export.py` downloads new receipts as raw JSON into `raw_receipts`, the source of truth
2. `ingest/parse_receipts.py` parses them into stores, receipts, items and discounts
3. Receipts whose items don't add up to the total to the cent are quarantined with the reason
4. `ingest/load_catalog.py` loads `catalog/products.csv`: receipt name → product → group → category
5. `web/app.py` serves the pages straight from PostgreSQL

## Deployment

- One container image for the nightly job and the web app, built by GitHub Actions and pushed to ghcr.io
- In the homelab: a Kubernetes CronJob and Deployment, rolled out with Flux (GitOps), secrets encrypted with SOPS

## Tech stack

Python 3.12 · PostgreSQL 18 · FastAPI · Jinja2 · HTMX · Chart.js · Docker · GitHub Actions · Kubernetes (k3s) · Flux

## Layout

```
analytics/      first exploration of the raw data
catalog/        product catalog as CSV: receipt name → product → group → category
db/             SQL migrations and the script that applies them
demo/           made-up receipts and the script that generates them
ingest/         the nightly job: download, parse, load the catalog
tests/          parser tests, also run against every demo receipt
web/            the web app: routes, HTML templates, CSS
compose.yaml    the demo setup
Dockerfile      one image for the nightly job and the web app
```

## Development

- Conda env from `environment.yml`, includes a local PostgreSQL 18
- `DATABASE_URL` selects the database; default is the local server
- `pytest` runs the tests
- Without Docker, the demo runs like this in the conda env:

```
initdb -D data/demo-db -U postgres
pg_ctl -D data/demo-db -l data/demo-db.log start
createdb -U postgres receipts
python db/migrate.py
python ingest/import_raw_files.py demo/receipts
python ingest/parse_receipts.py
python ingest/load_catalog.py
uvicorn web.app:app
```

## Disclaimer

Not affiliated with or endorsed by Lidl. The Lidl Plus API is not public; this
project only reads the receipts of my own account.
