import os
import psycopg
from dotenv import load_dotenv
from utils.errors import ConfigurationError

load_dotenv()


def get_connection():
    dsn = os.getenv("DATABASE_URL")
    options = {"connect_timeout": 10}
    if os.getenv("DB_SSLMODE"):
        options["sslmode"] = os.environ["DB_SSLMODE"]
    if dsn:
        return psycopg.connect(dsn, **options)
    settings = {"host": os.getenv("DB_HOST"), "port": os.getenv("DB_PORT", "5432"),
                "dbname": os.getenv("DB_NAME"), "user": os.getenv("DB_USER"),
                "password": os.getenv("DB_PASSWORD")}
    if not all(settings[k] for k in ("host", "dbname", "user")):
        raise ConfigurationError("Database connection is not configured")
    return psycopg.connect(**settings, **options)
