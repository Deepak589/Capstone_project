"""In-memory fakes for ports. Domain and agent tests use these, never live services."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel

from filingcheck.domain.accounts import User
from filingcheck.domain.errors import EmailTakenError
from filingcheck.domain.llm import LLMResult, Message
from filingcheck.domain.retrieval import Chunk, FilingRecord, text_hash


class FakeLLM:
    def __init__(self, reply: str = "ok") -> None:
        self.reply = reply
        self.calls: list[list[Message]] = []
        self.thinking: list[bool] = []

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        self.calls.append(list(messages))
        self.thinking.append(thinking)
        parsed = schema.model_validate_json(self.reply) if schema else None
        return LLMResult(text=self.reply, parsed=parsed, model="fake")


class QueuedLLM:
    """LLMPort fake: answers (or raises) from a queue, one item per call; records messages."""

    def __init__(self, replies: Sequence[str | Exception]) -> None:
        self.replies = list(replies)
        self.calls: list[list[Message]] = []

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        self.calls.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        parsed = schema.model_validate_json(reply) if schema else None
        return LLMResult(text=reply, parsed=parsed, model="fake", input_tokens=7, output_tokens=3)


class FakeClock:
    """Deterministic time for rate-limit, retry and cache tests."""

    def __init__(self, start: float = 1000.0) -> None:
        self.t = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 6))
        self.t += seconds

    def advance(self, seconds: float) -> None:
        self.t += seconds


class RecordingFetcher:
    """SecFetcher fake: records URLs, returns canned JSON or text, can fail N times."""

    def __init__(
        self,
        responses: dict[str, dict[str, object]] | None = None,
        *,
        texts: dict[str, str] | None = None,
        fail_first: int = 0,
        retryable: bool = True,
    ) -> None:
        from filingcheck.domain.errors import SourceUnavailableError

        self._responses = responses or {}
        self._texts = texts or {}
        self._fail_left = fail_first
        self._error = lambda: SourceUnavailableError("boom", service="sec", retryable=retryable)
        self.urls: list[str] = []

    def get_json(self, url: str) -> dict[str, object]:
        self.urls.append(url)
        if self._fail_left > 0:
            self._fail_left -= 1
            raise self._error()
        return self._responses.get(url, {})

    def get_text(self, url: str) -> str:
        self.urls.append(url)
        if self._fail_left > 0:
            self._fail_left -= 1
            raise self._error()
        return self._texts[url]


class InMemoryFactRepository:
    """FactRepository fake: keeps the newest fact per (cik, metric, fiscal year, fiscal period)."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, int, str], object] = {}

    def upsert(self, facts: Sequence[object]) -> None:
        for f in facts:
            k = (f.cik, f.metric.value, f.period.fiscal_year, f.period.fiscal_period.value)  # type: ignore[attr-defined]
            old = self._rows.get(k)
            if old is None or f.filed >= old.filed:  # type: ignore[attr-defined]
                self._rows[k] = f

    def get_facts(self, cik: str, metric: object = None) -> list[object]:
        return [
            f
            for f in self._rows.values()
            if f.cik == cik and (metric is None or f.metric == metric)  # type: ignore[attr-defined]
        ]


class FakeCache:
    """KeyValueCache fake: a dict."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def set(self, key: str, value: str) -> None:
        self.data[key] = value


class RecordingTracer:
    """Tracer fake: keeps every event and generation."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, object]]] = []
        self.generations: list[dict[str, object]] = []

    def event(self, name: str, **data: object) -> None:
        self.events.append((name, data))

    def generation(self, name: str, **data: object) -> None:
        self.generations.append({"name": name, **data})


class InMemoryChunkStore:
    """ChunkRepository fake. Keyed by accession only (tests use one chunker version).
    `legacy(chunks)` stores chunks with no filings row, like the index before 20 Nov."""

    def __init__(self, existing: Sequence[str] = ()) -> None:
        self.chunks: list[Chunk] = []
        self.records: dict[str, FilingRecord] = {}
        self.added: list[tuple[list[Chunk], int]] = []
        self.hashes: dict[str, list[str]] = {a: ["legacy-hash"] for a in existing}

    def legacy(self, chunks: Sequence[Chunk]) -> None:
        for c in chunks:
            self.chunks.append(c)
            self.hashes.setdefault(c.metadata.accession, []).append(text_hash(c.text))

    def backfill_filings(self) -> int:
        return 0

    def get_filing(self, accession: str, *, chunker_version: str) -> FilingRecord | None:
        return self.records.get(accession)

    def stored_chunk_hashes(self, accession: str, *, chunker_version: str) -> list[str]:
        return list(self.hashes.get(accession, []))

    def save_filing(
        self,
        record: FilingRecord,
        chunks: Sequence[Chunk],
        vectors: Sequence[Sequence[float]],
        *,
        replace: bool = False,
    ) -> None:
        assert len(chunks) == len(vectors), "one vector per chunk"
        acc = record.accession
        if replace:
            self.chunks = [c for c in self.chunks if c.metadata.accession != acc]
            self.hashes[acc] = []
        if chunks:
            self.chunks += chunks
            self.added.append((list(chunks), len(vectors)))
        self.hashes.setdefault(acc, []).extend(text_hash(c.text) for c in chunks)
        self.records[acc] = record.model_copy(update={"n_chunks": len(self.hashes[acc])})


class FakeUserStore:
    """In-memory UserStore. Sessions never expire here; expiry is tested against Postgres."""

    def __init__(self) -> None:
        self.users: dict[str, tuple[User, str]] = {}
        self.sessions: dict[str, User] = {}
        self.schema_created = False

    def create_schema(self) -> None:
        self.schema_created = True

    def create_user(self, email: str, password_hash: str) -> User:
        if email in self.users:
            raise EmailTakenError(email)
        user = User(id=len(self.users) + 1, email=email)
        self.users[email] = (user, password_hash)
        return user

    def get_credentials(self, email: str) -> tuple[User, str] | None:
        return self.users.get(email)

    def create_session(self, user_id: int, token_hash: str, *, ttl_s: int) -> None:
        self.sessions[token_hash] = next(u for u, _ in self.users.values() if u.id == user_id)

    def user_for_session(self, token_hash: str) -> User | None:
        return self.sessions.get(token_hash)

    def delete_session(self, token_hash: str) -> None:
        self.sessions.pop(token_hash, None)
