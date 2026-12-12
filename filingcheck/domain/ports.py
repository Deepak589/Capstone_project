"""Ports: the interfaces the domain and agents depend on (dependency inversion).

Adapters in `filingcheck.adapters` implement these. Keep each port small
(interface segregation): one capability per Protocol.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel

from filingcheck.domain.accounts import HistoryEntry, HistoryItem, Usage, User
from filingcheck.domain.llm import LLMResult, Message
from filingcheck.domain.models import Claim, Company, Fact, Metric, Prediction
from filingcheck.domain.retrieval import (
    Chunk,
    Filing,
    FilingRecord,
    RetrievalFilter,
    RetrievedChunk,
)


@runtime_checkable
class LLMPort(Protocol):
    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult: ...

    """`thinking=False` asks for a direct answer with no reasoning step (cheaper, faster)."""


JsonDict = dict[str, Any]


@runtime_checkable
class JsonFetcher(Protocol):
    """Fetch a JSON document by URL. Raises SourceUnavailableError on failure."""

    def get_json(self, url: str) -> JsonDict: ...


@runtime_checkable
class TextFetcher(Protocol):
    """Fetch a document (filing HTML) by URL. Raises SourceUnavailableError on failure."""

    def get_text(self, url: str) -> str: ...


@runtime_checkable
class SecFetcher(JsonFetcher, TextFetcher, Protocol):
    """Both: what the SEC HTTP client and its decorators provide."""


@runtime_checkable
class CompanyResolver(Protocol):
    def resolve(self, query: str) -> Company | None:
        """Ticker or company name -> Company, or None if unknown."""
        ...


@runtime_checkable
class FactSource(Protocol):
    def get_facts(self, cik: str, metric: Metric | None = None) -> list[Fact]:
        """All reported facts for a company, optionally filtered by metric."""
        ...


@runtime_checkable
class FactRepository(Protocol):
    """Stores normalized facts. Also a `FactSource`, so stored facts can stand in for live SEC."""

    def upsert(self, facts: Sequence[Fact]) -> None:
        """Insert or update by (cik, metric, fiscal year, fiscal period). A fact from a
        later filing replaces an earlier one; an older filing never overwrites a newer one."""
        ...

    def get_facts(self, cik: str, metric: Metric | None = None) -> list[Fact]: ...


@runtime_checkable
class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


@runtime_checkable
class Reranker(Protocol):
    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """Relevance of each text to the query, higher is better."""
        ...


@runtime_checkable
class Retriever(Protocol):
    """Search filing chunks. Implementations must apply every hard filter in
    `filt` to all search legs (dense and sparse) before fusing results."""

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]: ...


@runtime_checkable
class ChunkReader(Protocol):
    def get_window(self, chunk_id: str, *, before: int, after: int) -> list[Chunk]:
        """The chunk and its neighbours in the same filing, in reading order; [] if unknown."""
        ...


@runtime_checkable
class FilingIndex(Protocol):
    def latest_filing(self, cik: str, *, as_of: date | None = None) -> FilingRecord | None:
        """The most recently filed stored 10-K or 10-Q with chunks (filed <= as_of)."""
        ...

    def filings(
        self, cik: str, *, fiscal_years: tuple[int, ...], as_of: date | None = None
    ) -> list[FilingRecord]:
        """Stored 10-K and 10-Q filings for those fiscal years, one per accession, newest
        first (filed <= as_of)."""
        ...


@runtime_checkable
class FilingSource(Protocol):
    def list_filings(self, cik: str, *, since: date, ticker: str | None = None) -> list[Filing]:
        """10-K / 10-Q filings filed on or after `since`, newest first, with fiscal period."""
        ...


@runtime_checkable
class ChunkRepository(Protocol):
    """Chunk index plus one `filings` row per (accession, chunker version) saying what was
    parsed. Append-only, except an explicit refresh that replaces one filing's chunks."""

    def backfill_filings(self) -> int:
        """Create rows (parse_hash None) for stored chunks that have none, from the chunks
        alone (no embedding). Returns rows created."""
        ...

    def get_filing(self, accession: str, *, chunker_version: str) -> FilingRecord | None: ...

    def stored_chunk_hashes(self, accession: str, *, chunker_version: str) -> list[str]:
        """`chunk_hash` of the filing's stored chunks in chunk order; [] if none."""
        ...

    def save_filing(
        self,
        record: FilingRecord,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        *,
        replace: bool = False,
    ) -> None:
        """Chunks and the filings row in ONE transaction (`n_chunks` recounted from stored
        rows). `replace` first deletes the filing's chunks for that version; any failure
        leaves the old chunks and row as they were."""
        ...


@runtime_checkable
class Verifier(Protocol):
    """Checks one claim. Implemented by the full system and by each baseline, so the eval
    treats them the same (business question 3)."""

    name: str

    def verify(self, claim: Claim) -> Prediction: ...


@runtime_checkable
class KeyValueCache(Protocol):
    """String key/value store for caches. Never raises: a broken cache behaves as a miss,
    because caching only saves money and must never fail a check."""

    def get(self, key: str) -> str | None: ...

    def set(self, key: str, value: str) -> None: ...


@runtime_checkable
class Tracer(Protocol):
    """Observability sink. Never raises: losing a trace must not fail a check."""

    def event(self, name: str, **data: object) -> None: ...

    def generation(self, name: str, **data: object) -> None:
        """One LLM call: model, input, output, input/output tokens, latency, cache flag, error."""
        ...


@runtime_checkable
class UserStore(Protocol):
    """Accounts and login sessions. Stores hashes only: password hashes come from
    `domain.accounts.hash_password`, session keys from `hash_token`."""

    def create_schema(self) -> None: ...

    def create_user(self, email: str, password_hash: str) -> User:
        """Raises EmailTakenError if the email already has an account."""
        ...

    def get_credentials(self, email: str) -> tuple[User, str] | None:
        """The user and their password hash, or None if no such email."""
        ...

    def create_session(self, user_id: int, token_hash: str, *, ttl_s: int) -> None: ...

    def user_for_session(self, token_hash: str) -> User | None:
        """None if the session is unknown or expired."""
        ...

    def delete_session(self, token_hash: str) -> None: ...

    def delete_sessions(self, user_id: int, *, keep: str | None = None) -> None:
        """Every session of the user except the one whose hash is `keep`."""
        ...

    def set_password(self, user_id: int, password_hash: str) -> None: ...

    def delete_user(self, user_id: int) -> None:
        """Also deletes the user's sessions and history (ON DELETE CASCADE)."""
        ...


@runtime_checkable
class HistoryStore(Protocol):
    """Each user's past checks and questions. Every read and delete is scoped to one user."""

    def create_schema(self) -> None: ...

    def add(
        self,
        user_id: int,
        kind: Literal["check", "ask"],
        *,
        title: str,
        summary: str,
        request: dict[str, Any],
        result: dict[str, Any],
        cost_usd: float,
    ) -> int: ...

    def recent(self, user_id: int, *, limit: int) -> list[HistoryItem]:
        """Newest first."""
        ...

    def get(self, user_id: int, entry_id: int) -> HistoryEntry | None: ...

    def delete(self, user_id: int, entry_id: int) -> bool: ...

    def clear(self, user_id: int) -> int: ...

    def usage(self, user_id: int, *, since: date) -> Usage: ...
