"""Apply the idempotent schema and additive migrations in one transaction."""

from pathlib import Path

from app.core.db import get_conn


def main() -> None:
    root = Path(__file__).resolve().parent
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout = '10s'")
        for path in [root / "schema.sql", *sorted((root / "migrations").glob("*.sql"))]:
            cur.execute(path.read_text())
            print(f"Applied {path.name}")


if __name__ == "__main__":
    main()
