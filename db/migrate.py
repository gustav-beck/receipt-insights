"""Apply pending SQL migrations from db/migrations to the database.

Each file runs once, in name order, inside its own transaction: if a file fails,
none of its changes are kept. Applied files are recorded in schema_migrations.

Run from the repository root:  python db/migrate.py
The database is taken from DATABASE_URL (default: the local development server).
"""

import os
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
DEFAULT_URL = "postgresql://postgres@localhost/receipts"


def main() -> None:
    url = os.environ.get("DATABASE_URL", DEFAULT_URL)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version     text PRIMARY KEY,
                applied_at  timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        pending = [p for p in sorted(MIGRATIONS_DIR.glob("*.sql")) if p.stem not in applied]

        if not pending:
            print("Database is up to date.")
            return
        for path in pending:
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
            print(f"Applied {path.name}")


if __name__ == "__main__":
    main()
