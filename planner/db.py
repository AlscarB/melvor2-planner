"""
db.py - one place that knows how to connect to the database.
Used by both the loader (on your PC) and the website (online).

Settings come from .env (same names as the OSRS tracker):
    TIDB_HOST, TIDB_PORT, TIDB_USER, TIDB_PASSWORD, TIDB_DATABASE
Optional: TIDB_SSL_CA (otherwise certifi's certificates are used for TiDB).
The older DB_ names still work as a fallback.
"""
import os
import sys
from pathlib import Path

import pymysql
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def env(*names, default=None, required=True):
    """Return the first of these environment variables that is set."""
    for name in names:
        if os.environ.get(name):
            return os.environ[name]
    if default is not None or not required:
        return default
    sys.exit(f"Missing setting in .env: {names[0]}")


def connect(settings: dict | None = None):
    """Open a connection. `settings` lets the website pass its own secrets
    (Streamlit keeps them in secrets.toml instead of .env)."""
    if settings:
        os.environ.update({k: str(v) for k, v in settings.items()})
    load_dotenv(PROJECT_ROOT / ".env")
    host = env("TIDB_HOST", "DB_HOST", default="localhost")

    # TiDB Cloud only accepts encrypted (SSL/TLS) connections.
    ca = env("TIDB_SSL_CA", "TIDB_CA_PATH", "DB_SSL_CA", required=False)
    if ca:
        ssl = {"ca": ca}
    elif "tidbcloud.com" in host:
        import certifi
        ssl = {"ca": certifi.where()}
    else:
        ssl = None  # local MySQL/MariaDB for testing

    return pymysql.connect(
        host=host,
        port=int(env("TIDB_PORT", "DB_PORT", default="4000")),
        user=env("TIDB_USER", "DB_USER"),
        password=env("TIDB_PASSWORD", "DB_PASSWORD"),
        database=env("TIDB_DATABASE", "TIDB_DB", "TIDB_DB_NAME", "DB_NAME"),
        ssl=ssl,
        autocommit=False,
    )
