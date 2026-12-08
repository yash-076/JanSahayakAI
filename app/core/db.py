"""Database connection helper and audit logging."""

from contextlib import contextmanager
from typing import Any, Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.config import settings


@contextmanager
def get_conn() -> Iterator[psycopg.Connection]:
    """Yield a psycopg connection with dict_row factory and automatic commit/rollback."""
    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL is empty. Set DATABASE_URL in your .env file before connecting."
        )

    conn = psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=10)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def audit(
    conn: psycopg.Connection,
    actor: str,
    action: str,
    entity: str,
    entity_id: str,
    detail: dict[str, Any] | None = None,
) -> None:
    """Record an AI decision or human action in audit_log."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO audit_log (actor, action, entity, entity_id, detail)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (actor, action, entity, str(entity_id), Jsonb(detail or {})),
        )
