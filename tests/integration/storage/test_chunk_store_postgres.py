"""Real Postgres + pgvector. A word-hash embedder stands in for BGE-M3 so the dense leg is
deterministic: texts sharing words have similar vectors."""

import hashlib
import math
from collections.abc import Iterator, Sequence
from datetime import date

import psycopg
import pytest

from filingcheck.adapters.storage.chunk_store import PgVectorChunkStore
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import FiscalPeriod
from filingcheck.domain.ports import ChunkRepository, Retriever
from filingcheck.domain.retrieval import (
    Chunk,
    ChunkMetadata,
    FilingRecord,
    RetrievalFilter,
    Section,
    text_hash,
)

DIM = 1024
AAPL, MSFT = "0000320193", "0000789019"


class _WordHashEmbedder:
    model_name = "word-hash"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * DIM
            for w in t.lower().split():
                v[int(hashlib.md5(w.strip(".,").encode()).hexdigest(), 16) % DIM] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


def _chunk(
    text: str,
    *,
    cik: str = AAPL,
    accession: str = "a-1",
    index: int = 0,
    fy: int = 2024,
    fp: FiscalPeriod = FiscalPeriod.FY,
    filed: date = date(2024, 11, 1),
    section: Section = Section.RISK_FACTORS,
    form: str = "10-K",
) -> Chunk:
    return Chunk(
        id=f"{accession}:v1:{index}",
        text=text,
        metadata=ChunkMetadata(
            cik=cik,
            form=form,
            accession=accession,
            filed=filed,
            fiscal_year=fy,
            fiscal_period=fp,
            period_end=date(fy, 9, 28),
            section=section,
            section_title="Item 1A. Risk Factors",
            chunk_index=index,
        ),
    )


@pytest.fixture
def store(dsn: str) -> Iterator[PgVectorChunkStore]:
    s = PgVectorChunkStore(dsn, _WordHashEmbedder(), dim=DIM)
    s.create_schema()
    with psycopg.connect(dsn) as conn:
        conn.execute("TRUNCATE chunks, filings")
    yield s


def _add(store: PgVectorChunkStore, *chunks: Chunk) -> None:
    store.add(chunks, _WordHashEmbedder().embed([c.text for c in chunks]), chunker_version="v1")


def _filter(**kw: object) -> RetrievalFilter:
    return RetrievalFilter(ciks=(AAPL,), **kw)  # type: ignore[arg-type]


def test_store_is_a_retriever_and_chunk_repository(store: PgVectorChunkStore) -> None:
    assert isinstance(store, Retriever) and isinstance(store, ChunkRepository)


def test_hard_filters_hold_on_both_legs(store: PgVectorChunkStore) -> None:
    text = "suppliers in Asia could disrupt manufacturing"
    _add(
        store,
        _chunk(text, accession="ok", fy=2024),
        _chunk(text, accession="other-co", cik=MSFT),
        _chunk(text, accession="old-year", fy=2021),
        _chunk(text, accession="too-late", filed=date(2026, 12, 1)),
        _chunk(text, accession="quarter", fp=FiscalPeriod.Q2, form="10-Q"),
    )
    filt = _filter(
        fiscal_years=(2024, 2023),
        fiscal_periods=(FiscalPeriod.FY,),
        forms=("10-K",),
        as_of=date(2026, 11, 3),
    )
    hits = store.search(text, filt, k=10)
    assert [h.chunk.metadata.accession for h in hits] == ["ok"]


def test_too_few_hits_is_not_relaxed(store: PgVectorChunkStore) -> None:
    _add(store, _chunk("suppliers in Asia", fy=2020))
    assert store.search("suppliers", _filter(fiscal_years=(2024,)), k=5) == []


def test_keyword_leg_matches_numbers_and_item_headings(store: PgVectorChunkStore) -> None:
    _add(
        store,
        _chunk("Total net sales were 391,035 million dollars", accession="num", index=0),
        _chunk("See Item 1A of this report for risks", accession="item", index=0),
        *[_chunk(f"unrelated filler text number {i}", accession=f"f{i}") for i in range(20)],
    )
    assert store.search("391,035", _filter(), k=1)[0].chunk.metadata.accession == "num"
    assert store.search("Item 1A", _filter(), k=1)[0].chunk.metadata.accession == "item"


def test_relevant_chunk_ranks_first_and_round_trips(store: PgVectorChunkStore) -> None:
    target = _chunk("The Company depends on outsourcing partners in Asia", accession="t")
    _add(
        store,
        target,
        _chunk("Net sales increased compared with the prior year", accession="x"),
        _chunk("Foreign exchange rates may affect gross margin", accession="y"),
    )
    (top, *_) = store.search("depends on outsourcing partners in Asia", _filter(), k=3)
    assert top.chunk == target
    assert top.score > 0


def test_prefer_year_and_section_boost_ranking(store: PgVectorChunkStore) -> None:
    text = "competition in markets for smartphones is intense"
    _add(
        store,
        _chunk(text, accession="prior", fy=2023, section=Section.MDNA),
        _chunk(text, accession="exact", fy=2024, section=Section.RISK_FACTORS),
    )
    filt = _filter(
        fiscal_years=(2024, 2023),
        prefer_fiscal_year=2024,
        prefer_sections=(Section.RISK_FACTORS,),
    )
    assert store.search(text, filt, k=2)[0].chunk.metadata.accession == "exact"


def test_add_is_idempotent_and_has_filing(store: PgVectorChunkStore) -> None:
    c = _chunk("text", accession="acc-9")
    assert not store.has_filing("acc-9", chunker_version="v1")
    _add(store, c)
    _add(store, c)
    assert store.has_filing("acc-9", chunker_version="v1")
    assert not store.has_filing("acc-9", chunker_version="v2")
    assert len(store.search("text", _filter(), k=10)) == 1


def test_any_company_searches_across_companies_but_keeps_as_of(store: PgVectorChunkStore) -> None:
    text = "suppliers in Asia could disrupt manufacturing"
    _add(
        store,
        _chunk(text, accession="apple"),
        _chunk(text, accession="msft", cik=MSFT),
        _chunk(text, accession="late", filed=date(2026, 12, 1)),
    )
    hits = store.search(text, RetrievalFilter(any_company=True, as_of=date(2026, 11, 3)), k=10)
    assert sorted(h.chunk.metadata.accession for h in hits) == ["apple", "msft"]


def test_build_retriever_wires_rerank_switch(dsn: str) -> None:
    from filingcheck.bootstrap import build_retriever
    from filingcheck.config import Settings
    from filingcheck.retrieval.search.rerank import RerankingRetriever

    # models load lazily: wiring needs Postgres but no model download
    model = "BAAI/bge-reranker-v2-m3"
    assert isinstance(
        build_retriever(Settings(database_url=dsn, rerank_model=model)), RerankingRetriever
    )
    plain = build_retriever(Settings(database_url=dsn))  # default: no reranker
    assert isinstance(plain, PgVectorChunkStore)


def test_get_window_reads_neighbours_of_the_same_filing(store: PgVectorChunkStore) -> None:
    from filingcheck.domain.ports import ChunkReader

    assert isinstance(store, ChunkReader)
    _add(store, *[_chunk(f"p{i}", accession="a", index=i) for i in range(5)])
    _add(store, _chunk("other filing", accession="b", index=2))
    window = store.get_window("a:v1:2", before=1, after=5)
    assert [c.text for c in window] == ["p1", "p2", "p3", "p4"]
    assert store.get_window("nope", before=1, after=1) == []


def test_agent_factory_wires_real_stores_without_network(dsn: str) -> None:
    from filingcheck.agents.claim_agent import ClaimAgent
    from filingcheck.bootstrap import default_verifier_factory
    from filingcheck.config import Settings

    s = Settings(
        database_url=dsn,
        anthropic_api_key="sk-test",
        sec_user_agent="CI test ci@example.com",
        facts_as_of=date(2026, 11, 3),
    )
    agent = default_verifier_factory().create("filingcheck_agent", s)
    assert isinstance(agent, ClaimAgent)
    crag = default_verifier_factory().create("filingcheck_crag", s)
    assert isinstance(crag, ClaimAgent) and crag.name == "filingcheck_crag"


def test_sample_passages_is_seeded_per_company_and_skips_tables_and_late_filings(
    store: PgVectorChunkStore,
) -> None:
    long = "x " * 250
    _add(
        store,
        *[_chunk(f"{long}{i}", accession="a", index=i) for i in range(6)],
        *[_chunk(f"{long}m{i}", accession="m", index=i, cik=MSFT) for i in range(6)],
        _chunk("short", accession="s"),
        _chunk(f"{long}mdna", accession="other-section", section=Section.OTHER),
        _chunk(f"{long}late", accession="late", filed=date(2026, 12, 1)),
    )
    kw = {"sections": (Section.RISK_FACTORS,), "min_chars": 400, "as_of": date(2026, 11, 3)}
    first = store.sample_passages((AAPL, MSFT), per_company=2, seed=42, **kw)
    assert first == store.sample_passages((AAPL, MSFT), per_company=2, seed=42, **kw)
    assert sorted(c.metadata.cik for c in first) == [AAPL, AAPL, MSFT, MSFT]
    assert {c.metadata.accession for c in first} <= {"a", "m"}
    assert first != store.sample_passages((AAPL, MSFT), per_company=2, seed=7, **kw)


def test_has_span_needs_the_exact_text_in_a_chunk_of_that_filing_and_company(
    store: PgVectorChunkStore,
) -> None:
    text = "Substantially all of the Company's hardware products are made in Asia. Next."
    _add(store, _chunk(text, accession="a"), _chunk("other words", accession="m", cik=MSFT))
    span = "hardware products are made in Asia."
    assert store.has_span("a", AAPL, span)
    assert not store.has_span("a", AAPL, span.upper())  # verbatim, not case-folded
    assert not store.has_span("a", MSFT, span)  # another company's filing
    assert not store.has_span("m", MSFT, span)
    assert not store.has_span("a", AAPL, "")


# --- filings table (20 Nov) -----------------------------------------------------------------


def _record(accession: str = "acc", parse: str | None = "p1", n_chunks: int = 0) -> FilingRecord:
    return FilingRecord(
        accession=accession, cik=AAPL, form="10-K", filed=date(2024, 11, 1), fiscal_year=2024,
        fiscal_period=FiscalPeriod.FY, period_end=date(2024, 9, 28), chunker_version="v1",
        parse_hash=parse, n_blocks=7, n_chunks=n_chunks,
    )  # fmt: skip


def _vecs(*chunks: Chunk) -> list[list[float]]:
    return _WordHashEmbedder().embed([c.text for c in chunks])


def test_schema_is_idempotent_and_additive(store: PgVectorChunkStore) -> None:
    _add(store, _chunk("kept", accession="k"))
    store.create_schema()
    store.create_schema()
    assert store.stored_chunk_hashes("k", chunker_version="v1") == [text_hash("kept")]


def test_backfill_creates_rows_from_stored_chunks_once(store: PgVectorChunkStore) -> None:
    _add(store, *[_chunk(f"p{i}", accession="old", index=i) for i in range(3)])
    _add(store, _chunk("q", accession="old2"))
    assert store.get_filing("old", chunker_version="v1") is None
    assert store.backfill_filings() == 2
    assert store.backfill_filings() == 0  # idempotent
    rec = store.get_filing("old", chunker_version="v1")
    assert rec is not None
    assert (rec.n_chunks, rec.parse_hash, rec.n_blocks) == (3, None, None)
    assert (rec.cik, rec.form, rec.fiscal_year, rec.fiscal_period) == (
        AAPL, "10-K", 2024, FiscalPeriod.FY,
    )  # fmt: skip
    assert store.get_filing("old", chunker_version="v2") is None


def test_save_filing_row_matches_stored_chunk_count(store: PgVectorChunkStore) -> None:
    chunks = [_chunk(f"p{i}", accession="acc", index=i) for i in (1, 0, 2)]
    store.save_filing(_record(n_chunks=99), chunks, _vecs(*chunks))
    store.save_filing(_record(n_chunks=99), chunks[:1], _vecs(chunks[0]))  # duplicate: no-op
    rec = store.get_filing("acc", chunker_version="v1")
    assert rec is not None and (rec.n_chunks, rec.parse_hash, rec.n_blocks) == (3, "p1", 7)
    hashes = store.stored_chunk_hashes("acc", chunker_version="v1")
    assert hashes == [text_hash(t) for t in ("p0", "p1", "p2")]  # chunk order
    with psycopg.connect(store._dsn) as conn:
        (model,) = conn.execute("SELECT embed_model FROM filings").fetchone()  # type: ignore[misc]
    assert model == "word-hash"


def test_zero_chunk_filing_gets_a_row_with_zero(store: PgVectorChunkStore) -> None:
    store.save_filing(_record("empty"), [], [])
    rec = store.get_filing("empty", chunker_version="v1")
    assert rec is not None and rec.n_chunks == 0


def test_refresh_replaces_chunks_in_one_transaction(store: PgVectorChunkStore) -> None:
    old = [_chunk(f"old {i}", accession="acc", index=i) for i in range(3)]
    store.save_filing(_record(), old, _vecs(*old))
    new = [_chunk("new 0", accession="acc", index=0)]
    store.save_filing(_record(parse="p2"), new, _vecs(*new), replace=True)
    assert store.stored_chunk_hashes("acc", chunker_version="v1") == [text_hash("new 0")]
    rec = store.get_filing("acc", chunker_version="v1")
    assert rec is not None and (rec.parse_hash, rec.n_chunks) == ("p2", 1)


def test_failed_refresh_rolls_back_and_keeps_old_chunks(store: PgVectorChunkStore) -> None:
    old = [_chunk(f"old {i}", accession="acc", index=i) for i in range(3)]
    store.save_filing(_record(), old, _vecs(*old))
    new = [_chunk("new 0", accession="acc", index=0), _chunk("new 1", accession="acc", index=1)]
    bad = [_vecs(new[0])[0], [0.1, 0.2]]  # 2nd vector has the wrong dimension: insert fails
    with pytest.raises(ExternalServiceError):
        store.save_filing(_record(parse="p2"), new, bad, replace=True)  # after the DELETE
    assert store.stored_chunk_hashes("acc", chunker_version="v1") == [
        text_hash(f"old {i}") for i in range(3)
    ]
    rec = store.get_filing("acc", chunker_version="v1")
    assert rec is not None and (rec.parse_hash, rec.n_chunks) == ("p1", 3)


def test_latest_filing_is_newest_with_chunks_and_respects_as_of(store: PgVectorChunkStore) -> None:
    from filingcheck.domain.ports import FilingIndex

    assert isinstance(store, FilingIndex)
    assert store.latest_filing(AAPL) is None
    k = _chunk("annual", accession="k", filed=date(2025, 10, 31), fy=2025)
    q = _chunk(
        "q1", accession="q", filed=date(2026, 1, 30), fy=2026, fp=FiscalPeriod.Q1, form="10-Q"
    )
    for acc, c in (("k", k), ("q", q)):
        rec = _record(acc).model_copy(update={
            "form": c.metadata.form, "filed": c.metadata.filed,
            "fiscal_year": c.metadata.fiscal_year, "fiscal_period": c.metadata.fiscal_period,
        })  # fmt: skip
        store.save_filing(rec, [c], _vecs(c))
    empty = _record("empty").model_copy(update={"filed": date(2026, 5, 1)})
    store.save_filing(empty, [], [])  # newest, but no chunks: skipped
    msft = _record("msft").model_copy(update={"cik": MSFT, "filed": date(2026, 6, 1)})
    m = _chunk("other company", accession="msft", cik=MSFT)
    store.save_filing(msft, [m], _vecs(m))

    latest = store.latest_filing(AAPL)
    assert latest is not None and (latest.accession, latest.fiscal_period) == ("q", FiscalPeriod.Q1)
    before = store.latest_filing(AAPL, as_of=date(2025, 12, 31))
    assert before is not None and before.accession == "k"


def test_filings_lists_one_row_per_accession_for_the_years_asked(store: PgVectorChunkStore) -> None:
    def save(acc: str, fy: int, filed: date, *, version: str = "v1", cik: str = AAPL) -> None:
        rec = _record(acc).model_copy(update={
            "fiscal_year": fy, "filed": filed, "chunker_version": version, "cik": cik,
        })  # fmt: skip
        store.save_filing(rec, [], [])

    save("k24", 2024, date(2024, 11, 1))
    save("k24", 2024, date(2024, 11, 1), version="v2")  # re-chunked: still one filing
    save("k25", 2025, date(2025, 10, 31))
    save("k23", 2023, date(2023, 11, 3))  # year not asked
    save("m25", 2025, date(2025, 7, 30), cik=MSFT)  # other company

    rows = store.filings(AAPL, fiscal_years=(2024, 2025))
    assert [r.accession for r in rows] == ["k25", "k24"]  # newest first
    later = store.filings(AAPL, fiscal_years=(2024, 2025), as_of=date(2025, 1, 1))
    assert [r.accession for r in later] == ["k24"]
