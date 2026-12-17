import logging
import os
import threading
from contextlib import contextmanager

from dotenv import load_dotenv
from psycopg2.pool import ThreadedConnectionPool

load_dotenv()

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL")
DB_SSLMODE = os.getenv("DB_SSLMODE", "require")
DB_POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
DB_POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))

_pool = None
_pool_lock = threading.Lock()


def _get_pool() -> ThreadedConnectionPool:
    """Lazily create one shared pool (opening a new SSL connection per request is slow)."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                if not DATABASE_URL:
                    raise RuntimeError("DATABASE_URL is not set")
                _pool = ThreadedConnectionPool(
                    DB_POOL_MIN, DB_POOL_MAX, DATABASE_URL, sslmode=DB_SSLMODE
                )
    return _pool


@contextmanager
def get_connection():
    """
    Borrow a connection from the pool.

    Commits when the block finishes, rolls back on error, and always returns
    the connection to the pool, so no connection leaks on early returns or exceptions.
    """
    pool = _get_pool()
    conn = pool.getconn()
    broken = False
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            broken = True
        raise
    finally:
        # Drop connections the server already closed (e.g. idle timeout on Supabase)
        pool.putconn(conn, close=broken or bool(conn.closed))


def close_pool():
    global _pool
    if _pool is not None:
        _pool.closeall()
        _pool = None
