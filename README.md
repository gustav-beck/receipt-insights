# receipt-insights

Imports my Lidl Plus receipts into PostgreSQL to analyse what I buy and spend.
Runs as a nightly job in my [homelab](https://github.com/GustavBeck02/homelab) cluster.

## How it works

1. `ingest/lidl_export.py` downloads new receipts as raw JSON into `raw_receipts`
2. `ingest/parse_receipts.py` parses them into stores, receipts, items and discounts
3. Receipts whose items don't add up to the total to the cent are quarantined, not imported
4. `ingest/load_catalog.py` loads `catalog/products.csv`: receipt name → product → group → category

## Layout

```
.github/workflows/
  image.yml             builds and publishes the image on every push to main
analytics/
  explore_lidl.py       first exploration of the raw data, still with its own parser
catalog/
  products.csv          hand-made product catalog, edit in VS Code or Excel (CSV UTF-8, ";")
data/                   not in Git: raw receipts as JSON, local database
db/
  migrations/           numbered SQL files; never edit one that has already run
  migrate.py            applies new files from migrations/, each exactly once
demo/
  receipts/             a year of made-up receipts in Lidl's JSON format
  make_receipts.py      generates them; prices and stories are set in the product list
ingest/                 everything the nightly job runs (copied into the image)
  import_raw_files.py   loads receipt JSON files into raw_receipts (old downloads, demo)
  lidl_export.py        downloads new receipts into raw_receipts, keeps the Lidl token fresh
  load_catalog.py       replaces the catalog tables with catalog/products.csv
  lidl_login.py         manual browser login to get a Lidl token (PC only)
  lidl_parser.py        turns one raw receipt (old JSON or newer HTML format) into items
  parse_receipts.py     parses new receipts into tables, or quarantines them
  pipeline.sh           the job itself: migrate, export, parse, load catalog
web/                    the web app (FastAPI), runs from the same image
  static/               CSS and other files served as they are
  templates/            HTML pages, filled in with data by Jinja
  app.py                routes and database queries
compose.yaml            the demo: database, demo receipts and web app
Dockerfile              builds the image for the nightly job and the web app
environment.yml         conda env for development on the PC
requirements.txt        Python packages in the image
```

## Demo

- `docker compose up --build`, then open http://localhost:8000
- Shows a year of made-up receipts from `demo/receipts`, loaded through the real import and parser

## Development

- Conda env from `environment.yml`, includes a local PostgreSQL 18
- `DATABASE_URL` selects the database; default is the local server
