"""In-memory fakes for ports. Domain and agent tests use these, never live services."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from filingcheck.domain.accounts import HistoryEntry, HistoryItem, Usage, User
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
        self.deleted: list[int] = []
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

    def delete_sessions(self, user_id: int, *, keep: str | None = None) -> None:
        self.sessions = {t: u for t, u in self.sessions.items() if u.id != user_id or t == keep}

    def set_password(self, user_id: int, password_hash: str) -> None:
        for email, (u, _) in self.users.items():
            if u.id == user_id:
                self.users[email] = (u, password_hash)

    def delete_user(self, user_id: int) -> None:
        self.users = {e: (u, h) for e, (u, h) in self.users.items() if u.id != user_id}
        self.delete_sessions(user_id)
        self.deleted.append(user_id)


class FakeHistoryStore:
    """In-memory HistoryStore. `usage` counts every entry: dates are tested against Postgres."""

    def __init__(self) -> None:
        self.entries: list[HistoryEntry] = []
        self.user_of: dict[int, int] = {}
        self.schema_created = False

    def create_schema(self) -> None:
        self.schema_created = True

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
    ) -> int:
        entry = HistoryEntry(
            id=len(self.user_of) + 1, kind=kind, title=title, summary=summary,
            cost_usd=cost_usd, created_at=datetime.now(UTC), request=request, result=result,
        )  # fmt: skip
        self.entries.append(entry)
        self.user_of[entry.id] = user_id
        return entry.id

    def _mine(self, user_id: int) -> list[HistoryEntry]:
        return [e for e in self.entries if self.user_of[e.id] == user_id]

    def recent(self, user_id: int, *, limit: int) -> list[HistoryItem]:
        mine = self._mine(user_id)[::-1][:limit]
        return [HistoryItem(**e.model_dump(exclude={"request", "result"})) for e in mine]

    def get(self, user_id: int, entry_id: int) -> HistoryEntry | None:
        return next((e for e in self._mine(user_id) if e.id == entry_id), None)

    def delete(self, user_id: int, entry_id: int) -> bool:
        e = self.get(user_id, entry_id)
        if e is not None:
            self.entries.remove(e)
        return e is not None

    def clear(self, user_id: int) -> int:
        mine = self._mine(user_id)
        self.entries = [e for e in self.entries if e not in mine]
        return len(mine)

    def usage(self, user_id: int, *, since: date) -> Usage:
        mine = self._mine(user_id)
        return Usage(
            since=since, checks=sum(e.kind == "check" for e in mine),
            questions=sum(e.kind == "ask" for e in mine), cost_usd=sum(e.cost_usd for e in mine),
        )  # fmt: skip
