"""Shared Postgres fixtures. Runs in its own `filingcheck_test` database so a test run
never touches ingested data."""

from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from filingcheck.adapters.storage.postgres import PostgresFactRepository
from filingcheck.config import Settings

TEST_DB = "filingcheck_test"


@pytest.fixture(scope="module")
def dsn() -> str:
    base = conninfo_to_dict(Settings().database_url)
    with psycopg.connect(make_conninfo(**base), autocommit=True) as admin:
        exists = admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,))
        if exists.fetchone() is None:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB)))
    return make_conninfo(**{**base, "dbname": TEST_DB})


@pytest.fixture
def repo(dsn: str) -> Iterator[PostgresFactRepository]:
    repo = PostgresFactRepository(dsn)
    repo.create_schema()
    with psycopg.connect(dsn) as conn:
        conn.execute("TRUNCATE facts")
    yield repo
