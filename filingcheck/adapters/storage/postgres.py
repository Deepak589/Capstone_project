"""Adapter: `FactRepository` on PostgreSQL (psycopg 3).

psycopg errors are translated into `ExternalServiceError` and never escape this module.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg

from filingcheck.adapters.sec.endpoints import normalize_cik
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import Fact, FiscalPeriod, Metric, Period

# One table, created idempotently. No migration tool yet: add Alembic when a second table needs it.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    cik             char(10) NOT NULL,
    metric          text     NOT NULL,
    fiscal_year     integer  NOT NULL,
    fiscal_period   text     NOT NULL,
    period_start    date,
    period_end      date     NOT NULL,
    value           numeric  NOT NULL,
    unit            text     NOT NULL,
    form            text     NOT NULL,
    accession       text     NOT NULL,
    filed           date     NOT NULL,
    source_concept  text     NOT NULL,
    PRIMARY KEY (cik, metric, fiscal_year, fiscal_period)
)
"""

_UPSERT = """
INSERT INTO facts (cik, metric, fiscal_year, fiscal_period, period_start, period_end,
                   value, unit, form, accession, filed, source_concept)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (cik, metric, fiscal_year, fiscal_period) DO UPDATE SET
    period_start = EXCLUDED.period_start, period_end = EXCLUDED.period_end,
    value = EXCLUDED.value, unit = EXCLUDED.unit, form = EXCLUDED.form,
    accession = EXCLUDED.accession, filed = EXCLUDED.filed,
    source_concept = EXCLUDED.source_concept
WHERE EXCLUDED.filed >= facts.filed
"""

_SELECT = """
SELECT cik, metric, fiscal_year, fiscal_period, period_start, period_end,
       value, unit, form, accession, filed, source_concept
FROM facts WHERE cik = %s AND (%s::text IS NULL OR metric = %s)
ORDER BY period_end, metric
"""


class PostgresFactRepository:
    def __init__(self, dsn: str, *, connect_timeout_s: int = 5) -> None:
        self._dsn = dsn
        self._timeout = connect_timeout_s

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        # ponytail: one connection per call, no pool; add psycopg_pool if ingest gets chatty
        try:
            with psycopg.connect(self._dsn, connect_timeout=self._timeout) as conn:
                yield conn
        except psycopg.Error as e:
            raise ExternalServiceError(f"postgres: {e}", service="postgres") from e

    def create_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def upsert(self, facts: Sequence[Fact]) -> None:
        rows = [
            (
                f.cik, f.metric.value, f.period.fiscal_year, f.period.fiscal_period.value,
                f.period.start, f.period.end, f.value, f.unit, f.form, f.accession,
                f.filed, f.source_concept,
            )
            for f in facts
        ]  # fmt: skip
        if not rows:
            return
        with self._connect() as conn:
            conn.cursor().executemany(_UPSERT, rows)

    def get_facts(self, cik: str, metric: Metric | None = None) -> list[Fact]:
        key = normalize_cik(cik)  # raises ConfigurationError before any connection
        name = metric.value if metric else None
        with self._connect() as conn:
            rows = conn.execute(_SELECT, (key, name, name)).fetchall()
        return [_to_fact(r) for r in rows]


def _to_fact(r: tuple[Any, ...]) -> Fact:
    cik, metric, fy, fp, start, end, value, unit, form, accn, filed, concept = r
    return Fact(
        cik=cik,
        metric=Metric(metric),
        period=Period(fiscal_year=fy, fiscal_period=FiscalPeriod(fp), start=start, end=end),
        value=value,
        unit=unit,
        form=form,
        accession=accn,
        filed=filed,
        source_concept=concept,
    )
