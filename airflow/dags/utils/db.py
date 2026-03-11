"""Postgres connection helper."""
import os
import psycopg2
from psycopg2.extras import RealDictCursor, execute_values
from contextlib import contextmanager


def get_conn_params():
    return {
        "host": os.getenv("POSTGRES_HOST", "postgres"),
        "dbname": os.getenv("POSTGRES_DB", "pharma_intel"),
        "user": os.getenv("POSTGRES_USER", "app"),
        "password": os.getenv("POSTGRES_PASSWORD", "changeme123"),
    }


@contextmanager
def get_connection():
    conn = psycopg2.connect(**get_conn_params())
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def get_cursor(dict_cursor=True):
    with get_connection() as conn:
        cursor_factory = RealDictCursor if dict_cursor else None
        cur = conn.cursor(cursor_factory=cursor_factory)
        try:
            yield cur
            conn.commit()
        finally:
            cur.close()


def fetch_all(query, params=None):
    with get_cursor() as cur:
        cur.execute(query, params)
        return cur.fetchall()


def fetch_one(query, params=None):
    with get_cursor() as cur:
        cur.execute(query, params)
        return cur.fetchone()


def execute(query, params=None):
    with get_cursor() as cur:
        cur.execute(query, params)


def execute_batch(query, params_list):
    with get_cursor() as cur:
        for params in params_list:
            cur.execute(query, params)


def get_watchlist():
    """Fetch active watchlist entries grouped by query_type."""
    rows = fetch_all(
        "SELECT query_type, query_value, priority FROM config.watchlist WHERE active = TRUE"
    )
    watchlist = {"condition": [], "intervention": [], "sponsor": []}
    for row in rows:
        watchlist.setdefault(row["query_type"], []).append(row)
    return watchlist


def get_watermark(source_name):
    """Get the last update date for a source."""
    row = fetch_one(
        "SELECT last_update_date FROM bronze.watermarks WHERE source_name = %s",
        (source_name,)
    )
    return row["last_update_date"] if row else None


def update_watermark(source_name, last_date):
    """Update watermark after successful ingestion."""
    execute(
        """INSERT INTO bronze.watermarks (source_name, last_update_date, last_ingestion_ts)
           VALUES (%s, %s, NOW())
           ON CONFLICT (source_name) DO UPDATE
           SET last_update_date = EXCLUDED.last_update_date,
               last_ingestion_ts = NOW()""",
        (source_name, last_date)
    )
