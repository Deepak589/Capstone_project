"""Ports: the interfaces the domain and agents depend on (dependency inversion).

Adapters in `filingcheck.adapters` implement these. Keep each port small
(interface segregation): one capability per Protocol.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from filingcheck.domain.llm import LLMResult, Message
from filingcheck.domain.models import Claim, Company, Fact, Metric, Verdict
from filingcheck.domain.retrieval import RetrievalFilter, RetrievedChunk


@runtime_checkable
class LLMPort(Protocol):
    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
    ) -> LLMResult: ...


JsonDict = dict[str, Any]


@runtime_checkable
class JsonFetcher(Protocol):
    """Fetch a JSON document by URL. Raises SourceUnavailableError on failure."""

    def get_json(self, url: str) -> JsonDict: ...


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
class Retriever(Protocol):
    """Search filing chunks. Implementations must apply every hard filter in
    `filt` to all search legs (dense and sparse) before fusing results."""

    def search(self, query: str, filt: RetrievalFilter, k: int = 8) -> list[RetrievedChunk]: ...


@runtime_checkable
class Verifier(Protocol):
    """Checks one claim. Implemented by the full system and by each baseline."""

    name: str

    def verify(self, claim: Claim) -> Verdict: ...


@runtime_checkable
class Tracer(Protocol):
    def event(self, name: str, **data: object) -> None: ...
