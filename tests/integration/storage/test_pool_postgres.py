"""Repository and chunk store on a shared psycopg_pool, as the API wires them."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg_pool import ConnectionPool

from filingcheck.adapters.storage.chunk_store import PgVectorChunkStore
from filingcheck.adapters.storage.postgres import PostgresFactRepository
from filingcheck.domain.errors import ExternalServiceError
from tests.integration.storage.test_chunk_store_postgres import DIM, _WordHashEmbedder


@pytest.fixture
def pool(dsn: str) -> Iterator[ConnectionPool]:
    p = ConnectionPool(dsn, min_size=1, max_size=2, open=True)
    yield p
    p.close()


def test_both_stores_share_the_pool_and_never_exceed_its_size(
    dsn: str, pool: ConnectionPool
) -> None:
    repo = PostgresFactRepository(dsn, pool=pool)
    store = PgVectorChunkStore(dsn, _WordHashEmbedder(), dim=DIM, pool=pool)
    repo.create_schema()
    store.create_schema()
    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(lambda _: repo.get_facts("999999"), range(16)))
    assert results == [[]] * 16
    assert pool.get_stats()["pool_max"] == 2  # type: ignore[comparison-overlap]
    assert pool.get_stats().get("connections_num", 0) <= 2


def test_an_exhausted_pool_raises_a_domain_error(dsn: str) -> None:
    with ConnectionPool(dsn, min_size=1, max_size=1, open=True) as one:
        repo = PostgresFactRepository(dsn, pool=one, connect_timeout_s=1)
        with one.connection(), pytest.raises(ExternalServiceError) as err:
            repo.get_facts("320193")
    assert err.value.service == "postgres"


def test_bootstrap_pool_is_sized_from_settings_and_checks_connections(dsn: str) -> None:
    from filingcheck.bootstrap import build_db_pool
    from filingcheck.config import Settings

    p = build_db_pool(Settings(database_url=dsn, db_pool_max=3))
    try:
        assert (p.min_size, p.max_size) == (1, 3)
        with p.connection() as conn:
            assert conn.execute("SELECT 1").fetchone() == (1,)
    finally:
        p.close()
