"""Lakebase connection helper shared within one independently deployed app.

Databricks Apps read a single Postgres URL from the `database/lakebase-url`
secret, matching the bootcamp repositories. Local development may set
DATABASE_URL directly.
"""
from __future__ import annotations

import base64
import os
from contextlib import contextmanager
from typing import Iterator

import psycopg
from databricks.sdk import WorkspaceClient
from psycopg.rows import dict_row

_w = WorkspaceClient()
_SCOPE = os.environ.get("LAKEBASE_SECRET_SCOPE", "database")
_KEY = os.environ.get("LAKEBASE_SECRET_KEY", "lakebase-url")


def _lakebase_url() -> str:
    local_url = os.environ.get("DATABASE_URL")
    if local_url:
        return local_url
    secret = _w.secrets.get_secret(scope=_SCOPE, key=_KEY)
    return base64.b64decode(secret.value).decode("utf-8")


@contextmanager
def connection() -> Iterator[psycopg.Connection]:
    """Yield a transactional psycopg connection returning dictionary rows."""
    with psycopg.connect(_lakebase_url(), row_factory=dict_row) as conn:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


# Alias used by the earlier homework files.
get_connection = connection


def run_query(sql: str, params: tuple | dict | None = None) -> list[dict]:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def run_write(sql: str, params: tuple | dict | None = None) -> int:
    with connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount
