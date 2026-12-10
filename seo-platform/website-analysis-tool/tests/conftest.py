"""Test-suite environment.

The app has no default database password (config.py: DATABASE_URL is
required), so importing config without DATABASE_URL fails fast. The
suite runs with SKIP_DB_TESTS=1 and never opens a real Postgres
connection; this dummy URL only lets the Settings object build. It is
not a real credential and nothing in the suite connects to it. An
operator-provided DATABASE_URL (already in the environment) is kept.
"""
import os

os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://wat-test:wat-test@localhost:5432/wat-test"
)
