"""Index filing text: list filings -> download -> sections -> chunks -> embed -> store.

Each filing gets a `filings` row (FilingRecord) written in the same transaction as its chunks,
with `parse_hash`, a fingerprint of the parser output the chunks came from. On a re-run a
stored filing is re-parsed from the local cache (no download, no embedding) and:
- same parse_hash and chunk count -> skipped;
- legacy row (no parse_hash): stamped only if the current parse reproduces the stored chunk
  hashes, else stale;
- parse_hash or chunk count differs -> listed as `stale`; replaced only with `refresh`, which
  deletes and re-writes that filing's chunks in one transaction.
`audit` only reads (plus legacy stamping): nothing is downloaded or embedded. One failing
filing or ticker never stops the rest; failures are reported.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

from filingcheck.adapters.sec.filing_text import html_to_blocks, split_sections
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.ports import (
    ChunkRepository,
    CompanyResolver,
    Embedder,
    FilingSource,
    TextFetcher,
)
from filingcheck.domain.retrieval import Chunk, Filing, FilingRecord, FilingSection, text_hash
from filingcheck.retrieval.chunking.section_chunker import (
    CHUNKER_VERSION,
    chunk_filing,
    embedding_text,
)


@dataclass
class TextIngestResult:
    ticker: str
    listed: int = 0  # 10-K/10-Q filings listed on EDGAR since `since`
    filings: int = 0  # downloaded and chunked this run
    skipped: int = 0  # stored and unchanged, or stored with no cached copy to check
    backfilled: int = 0  # legacy filings verified against the parser and stamped
    refreshed: int = 0  # stale filings replaced (refresh only)
    chunks: int = 0  # chunks embedded this run
    rows: int = 0  # listed filings with a filings row after the run
    stored_chunks: int = 0  # chunks stored for the listed filings after the run
    stale: list[str] = field(default_factory=list)  # "accession: reason"
    missing: list[str] = field(default_factory=list)  # audit: listed but nothing stored
    failed: list[str] = field(default_factory=list)  # "accession: reason"
    error: str | None = None


def parse_hash(sections: Sequence[FilingSection]) -> str:
    """SHA-256 of the parser output (section, title, each block's kind and text, in order).
    Covers `split_sections` too: the 0-chunk and one-row-heading bugs both lived there."""
    payload = [
        [s.section.value, s.title, [[b.is_table, b.text] for b in s.blocks]] for s in sections
    ]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()


@dataclass
class _Parsed:
    record: FilingRecord
    chunks: list[Chunk]


def _parse(filing: Filing, html: str) -> _Parsed:
    sections = split_sections(html_to_blocks(html))
    chunks = chunk_filing(filing, sections)
    record = FilingRecord(
        **filing.model_dump(exclude={"url"}),
        chunker_version=CHUNKER_VERSION,
        parse_hash=parse_hash(sections),
        n_blocks=sum(len(s.blocks) for s in sections),
        n_chunks=len(chunks),
    )
    return _Parsed(record, chunks)


def _stale_reason(old: FilingRecord | None, stored: list[str], new: _Parsed) -> str | None:
    if old is None or old.parse_hash is None:  # legacy: trust only a reproducible parse
        same = [text_hash(c.text) for c in new.chunks] == stored
        return None if same else "stored chunks differ from current parse"
    if old.parse_hash != new.record.parse_hash:
        return "parse changed"
    return _count_mismatch(old, stored)


def _count_mismatch(old: FilingRecord | None, stored: list[str]) -> str | None:
    if old is not None and old.n_chunks != len(stored):
        return f"n_chunks {old.n_chunks} != {len(stored)} stored"
    return None


def _one(
    filing: Filing,
    res: TextIngestResult,
    docs: TextFetcher,
    cached: Callable[[str], str | None],
    store: ChunkRepository,
    embedder: Embedder,
    *,
    refresh: bool,
    audit: bool,
) -> None:
    accn = filing.accession
    stored = store.stored_chunk_hashes(accn, chunker_version=CHUNKER_VERSION)
    old = store.get_filing(accn, chunker_version=CHUNKER_VERSION)
    if not stored:
        if audit:
            what = "filings row has 0 chunks" if old else "no chunks stored"
            res.missing.append(f"{accn}: {what}")
            return
        new = _parse(filing, docs.get_text(filing.url))
        if not new.chunks:  # never a silent success: nothing would be searchable
            store.save_filing(new.record, [], [])  # the 0-chunk state stays queryable
            res.failed.append(f"{accn}: no text chunks extracted")
            return
        vectors = embedder.embed([embedding_text(c) for c in new.chunks])
        store.save_filing(new.record, new.chunks, vectors)
        res.filings += 1
        res.chunks += len(new.chunks)
        return
    html = cached(filing.url)
    if html is None:  # can't re-parse; downloading would defeat the skip
        reason = _count_mismatch(old, stored)
        if reason:
            res.stale.append(f"{accn}: {reason}")
        else:
            res.skipped += 1
        return
    new = _parse(filing, html)
    reason = _stale_reason(old, stored, new)
    if reason is None and (old is None or old.parse_hash is None):
        store.save_filing(new.record, [], [])  # stamp the legacy filing, no re-embedding
        res.backfilled += 1
    elif reason is None:
        res.skipped += 1
    elif refresh and not audit and not new.chunks:  # never replace a filing with nothing
        res.failed.append(f"{accn}: no text chunks extracted")
    elif refresh and not audit:
        vectors = embedder.embed([embedding_text(c) for c in new.chunks])
        store.save_filing(new.record, new.chunks, vectors, replace=True)
        res.refreshed += 1
        res.chunks += len(new.chunks)
    else:
        res.stale.append(f"{accn}: {reason}")


def ingest_text(
    tickers: Sequence[str],
    resolver: CompanyResolver,
    filings: FilingSource,
    docs: TextFetcher,
    store: ChunkRepository,
    embedder: Embedder,
    *,
    since: date,
    cached: Callable[[str], str | None] | None = None,
    refresh: bool = False,
    audit: bool = False,
) -> list[TextIngestResult]:
    """`cached(url)` reads a filing document from the local cache only (None if absent)."""
    read_cache = cached or (lambda _url: None)
    results: list[TextIngestResult] = []
    for ticker in tickers:
        res = TextIngestResult(ticker)
        results.append(res)
        company = resolver.resolve(ticker)
        if company is None:
            res.error = "unknown ticker"
            continue
        try:
            listed = filings.list_filings(company.cik, since=since, ticker=company.ticker)
        except ExternalServiceError as e:
            res.error = str(e)
            continue
        res.listed = len(listed)
        for filing in listed:
            try:
                _one(filing, res, docs, read_cache, store, embedder, refresh=refresh, audit=audit)
                accn, v = filing.accession, CHUNKER_VERSION
                res.rows += store.get_filing(accn, chunker_version=v) is not None
                res.stored_chunks += len(store.stored_chunk_hashes(accn, chunker_version=v))
            except ExternalServiceError as e:
                res.failed.append(f"{filing.accession}: {e}")
    return results
