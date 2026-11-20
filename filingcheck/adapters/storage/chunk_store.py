"""Adapter: filing chunks in Postgres + pgvector. `ChunkRepository` and hybrid `Retriever`.

Search = filter first, then exact search (no HNSW: every query has a company, so the B-tree on
(cik, form, fiscal_year) narrows to a few thousand rows and an exact scan has perfect recall).
Two legs get the SAME hard filters, then Reciprocal Rank Fusion:
- dense: BGE-M3 inner product (vectors are normalised, so = cosine)
- keyword: Postgres full-text search, words OR-ed (an AND of every word matched 0/141
  positives in RAG_dev), ranked with ts_rank_cd (not true BM25: no IDF)
Hard filters are never relaxed: too few hits stays too few. psycopg errors never escape.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from typing import Any

import psycopg
from psycopg import sql

from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import FiscalPeriod
from filingcheck.domain.ports import Embedder
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    RetrievalFilter,
    RetrievedChunk,
    Section,
    boosted,
)

RRF_K = 60
CANDIDATES = 50  # per leg, before fusion

_COLUMNS = (
    "id, cik, ticker, form, accession, filed, fiscal_year, fiscal_period, period_end, "
    "section, section_title, is_table, chunk_index, parent_id, text"
)


def _schema(dim: int) -> str:
    return f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks (
    id              text PRIMARY KEY,
    cik             char(10) NOT NULL,
    ticker          text,
    form            text     NOT NULL,
    accession       text     NOT NULL,
    filed           date     NOT NULL,
    fiscal_year     integer  NOT NULL,
    fiscal_period   text     NOT NULL,
    period_end      date     NOT NULL,
    section         text     NOT NULL,
    section_title   text     NOT NULL,
    is_table        boolean  NOT NULL,
    chunk_index     integer  NOT NULL,
    parent_id       text,
    chunker_version text     NOT NULL,
    chunk_hash      text     NOT NULL,
    embed_model     text     NOT NULL,
    text            text     NOT NULL,
    embedding       vector({dim}) NOT NULL,
    tsv             tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    UNIQUE (accession, chunker_version, chunk_index)
);
CREATE INDEX IF NOT EXISTS chunks_filter ON chunks (cik, form, fiscal_year);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
"""


_INSERT = f"""
INSERT INTO chunks ({_COLUMNS}, chunker_version, chunk_hash, embed_model, embedding)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
ON CONFLICT (accession, chunker_version, chunk_index) DO NOTHING
"""


def _vector(v: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def _keyword_query(query: str) -> str:
    """'Item 1A risk' -> 'Item or 1A or risk' for websearch_to_tsquery, which never raises on
    odd input. Leading '-' (NOT) and quotes (phrase) are stripped so user text can't steer it."""
    words = (w.strip('-"') for w in query.split())
    return " or ".join(w for w in words if w)


def _where(f: RetrievalFilter) -> tuple[sql.Composed, list[Any]]:
    parts = [sql.SQL("TRUE") if f.any_company else sql.SQL("cik = ANY(%s)")]
    params: list[Any] = [] if f.any_company else [list(f.ciks)]
    if f.forms:
        parts.append(sql.SQL("form = ANY(%s)"))
        params.append(list(f.forms))
    if f.fiscal_years:
        parts.append(sql.SQL("fiscal_year = ANY(%s)"))
        params.append(list(f.fiscal_years))
    if f.fiscal_periods:
        parts.append(sql.SQL("fiscal_period = ANY(%s)"))
        params.append([p.value for p in f.fiscal_periods])
    if f.as_of is not None:
        parts.append(sql.SQL("filed <= %s"))
        params.append(f.as_of)
    return sql.SQL(" AND ").join(parts), params


def _to_chunk(r: tuple[Any, ...]) -> Chunk:
    (cid, cik, ticker, form, accn, filed, fy, fp, end, section, title, is_table, index,
     parent, text) = r  # fmt: skip
    return Chunk(
        id=cid,
        text=text,
        metadata=ChunkMetadata(
            cik=cik,
            ticker=ticker,
            form=form,
            accession=accn,
            filed=filed,
            fiscal_year=fy,
            fiscal_period=FiscalPeriod(fp),
            period_end=end,
            section=Section(section),
            section_title=title,
            is_table=is_table,
            chunk_index=index,
            parent_id=parent,
        ),
    )


class PgVectorChunkStore:
    def __init__(
        self, dsn: str, embedder: Embedder, *, dim: int = 1024, connect_timeout_s: int = 5
    ) -> None:
        self._dsn = dsn
        self._embedder = embedder
        self._dim = dim
        self._timeout = connect_timeout_s
        self._embed_model = str(getattr(embedder, "model_name", type(embedder).__name__))

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        try:
            with psycopg.connect(self._dsn, connect_timeout=self._timeout) as conn:
                yield conn
        except psycopg.Error as e:
            raise ExternalServiceError(f"postgres: {e}", service="postgres") from e

    def create_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(_schema(self._dim))  # trusted DDL, int dim

    def add(
        self,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        *,
        chunker_version: str,
    ) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("one vector per chunk")
        rows = []
        for c, v in zip(chunks, vectors, strict=True):
            m = c.metadata
            rows.append(
                (
                    c.id, m.cik, m.ticker, m.form, m.accession, m.filed, m.fiscal_year,
                    m.fiscal_period.value, m.period_end, m.section.value, m.section_title,
                    m.is_table, m.chunk_index, m.parent_id, c.text, chunker_version,
                    hashlib.sha256(c.text.encode()).hexdigest(), self._embed_model, _vector(v),
                )
            )  # fmt: skip
        if rows:
            with self._connect() as conn:
                conn.cursor().executemany(_INSERT, rows)

    def has_filing(self, accession: str, *, chunker_version: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM chunks WHERE accession = %s AND chunker_version = %s LIMIT 1",
                (accession, chunker_version),
            ).fetchone()
        return row is not None

    def has_span(self, accession: str, cik: str, span: str) -> bool:
        """True if `span` appears verbatim in a stored chunk of that filing and company."""
        if not span:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM chunks WHERE accession = %s AND cik = %s "
                "AND strpos(text, %s) > 0 LIMIT 1",
                (accession, cik, span),
            ).fetchone()
        return row is not None

    def sample_passages(
        self,
        ciks: Sequence[str],
        *,
        per_company: int,
        seed: int,
        sections: Sequence[Section],
        min_chars: int,
        as_of: date | None,
    ) -> list[Chunk]:
        """Seeded random prose passages per company (no tables), for building the golden set.
        Same seed, same index -> same sample."""
        q = sql.SQL(
            "SELECT {cols} FROM (SELECT *, row_number() OVER "
            "(PARTITION BY cik ORDER BY md5(id || %s)) AS rn FROM chunks "
            "WHERE cik = ANY(%s) AND NOT is_table AND section = ANY(%s) "
            "AND length(text) >= %s AND (%s::date IS NULL OR filed <= %s)) t "
            "WHERE rn <= %s ORDER BY cik, rn"
        ).format(cols=sql.SQL(_COLUMNS))
        params = (
            str(seed), list(ciks), [s.value for s in sections], min_chars, as_of, as_of,
            per_company,
        )  # fmt: skip
        with self._connect() as conn:
            return [_to_chunk(r) for r in conn.execute(q, params).fetchall()]

    def get_window(self, chunk_id: str, *, before: int, after: int) -> list[Chunk]:
        q = sql.SQL(
            "WITH c AS (SELECT accession, chunker_version, chunk_index FROM chunks WHERE id = %s) "
            "SELECT {cols} FROM chunks t JOIN c USING (accession, chunker_version) "
            "WHERE t.chunk_index BETWEEN c.chunk_index - %s AND c.chunk_index + %s "
            "ORDER BY t.chunk_index"
        ).format(cols=sql.SQL(", ".join(f"t.{c.strip()}" for c in _COLUMNS.split(","))))
        with self._connect() as conn:
            rows = conn.execute(q, (chunk_id, before, after)).fetchall()
        return [_to_chunk(r) for r in rows]

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]:
        (qvec,) = self._embedder.embed([query])
        where, params = _where(filt)
        cols = sql.SQL(_COLUMNS)  # constant column list
        dense = sql.SQL(
            "SELECT {cols} FROM chunks WHERE {where} ORDER BY embedding <#> %s::vector LIMIT %s"
        ).format(cols=cols, where=where)
        keyword = sql.SQL(
            "SELECT {cols} FROM chunks WHERE {where} "
            "AND tsv @@ websearch_to_tsquery('english', %s) "
            "ORDER BY ts_rank_cd(tsv, websearch_to_tsquery('english', %s)) DESC LIMIT %s"
        ).format(cols=cols, where=where)
        kw = _keyword_query(query)
        with self._connect() as conn:
            legs = [conn.execute(dense, [*params, _vector(qvec), CANDIDATES]).fetchall()]
            if kw:
                legs.append(conn.execute(keyword, [*params, kw, kw, CANDIDATES]).fetchall())
        return _fuse(legs, filt, k)


def _fuse(legs: list[list[tuple[Any, ...]]], filt: RetrievalFilter, k: int) -> list[RetrievedChunk]:
    scores: dict[str, float] = {}
    rows: dict[str, tuple[Any, ...]] = {}
    for leg in legs:
        for rank, r in enumerate(leg, start=1):
            scores[r[0]] = scores.get(r[0], 0.0) + 1.0 / (RRF_K + rank)
            rows[r[0]] = r
    out = []
    for cid, score in scores.items():
        chunk = _to_chunk(rows[cid])
        out.append(RetrievedChunk(chunk=chunk, score=boosted(score, chunk.metadata, filt)))
    out.sort(key=lambda h: h.score, reverse=True)
    return out[:k]
