import os
import threading
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo
from psycopg_pool import ConnectionPool
from utils.errors import ConfigurationError

load_dotenv()

_lock = threading.Lock()
_pool = None
_pool_conninfo = None


def _conninfo():
    options = {"connect_timeout": 10}
    if os.getenv("DB_SSLMODE"):
        options["sslmode"] = os.environ["DB_SSLMODE"]
    dsn = os.getenv("DATABASE_URL")
    if dsn:
        return make_conninfo(dsn, **options)
    settings = {"host": os.getenv("DB_HOST"), "port": os.getenv("DB_PORT", "5432"),
                "dbname": os.getenv("DB_NAME"), "user": os.getenv("DB_USER"),
                "password": os.getenv("DB_PASSWORD")}
    if not all(settings[k] for k in ("host", "dbname", "user")):
        raise ConfigurationError("Database connection is not configured")
    return make_conninfo(**settings, **options)


def get_connection():
    """Borrow a pooled connection: commits on success, rolls back on error."""
    global _pool, _pool_conninfo
    conninfo = _conninfo()
    with _lock:
        if _pool is None or _pool.closed or _pool_conninfo != conninfo:
            if _pool is not None:
                _pool.close()
            _pool = ConnectionPool(conninfo, min_size=1, max_size=int(os.getenv("DB_POOL_SIZE", "10")),
                                   timeout=10, check=ConnectionPool.check_connection, open=True)
            _pool_conninfo = conninfo
        pool = _pool
    return pool.connection()


def close_pool():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None
