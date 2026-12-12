"""FastAPI middleware between the Next.js UI and the verifier (driving adapter).

Run: uvicorn filingcheck.api.app:app --port 8000
The verifier (embedding model, DB, MCP tools) is built on the first check, not at import.
Every request needs an `X-API-Key` from API_KEYS (the Next.js server holds it). With a user
store, checks also need a login session (`Authorization: Bearer <token>` from /v1/auth/login)
and are rate limited per user; without one, per key. Claims run in parallel on a bounded
thread pool; /v1/check/stream sends each verdict as it finishes.
"""

from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

import anyio
from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

from filingcheck.application.ask import MAX_QUESTION_CHARS, Answer, FilingAsker
from filingcheck.application.claim_filter import ClaimFilter
from filingcheck.application.split_draft import split_draft
from filingcheck.domain.accounts import (
    HistoryEntry,
    HistoryItem,
    Usage,
    User,
    hash_password,
    hash_token,
    new_session_token,
    normalize_email,
    verify_password,
)
from filingcheck.domain.errors import EmailTakenError, FilingCheckError, ToolInputError
from filingcheck.domain.models import Claim, Label, Prediction
from filingcheck.domain.ports import HistoryStore, UserStore, Verifier

log = logging.getLogger(__name__)

MAX_DRAFT_CHARS = 5000
MAX_CLAIMS = 10  # bounds spend per request: max_cost_per_claim_usd x MAX_CLAIMS
ORIGINS = ["http://localhost:3001", "http://127.0.0.1:3001"]
WINDOW_S = 60.0
SESSION_TTL_S = 7 * 24 * 3600
_DUMMY_HASH = hash_password("timing-equaliser")  # unknown email costs the same as a wrong pw
T = TypeVar("T")
_bearer = HTTPBearer(auto_error=False)  # login session: `Authorization: Bearer <token>`


class CheckRequest(BaseModel):
    draft: str = Field(min_length=1, max_length=MAX_DRAFT_CHARS)


class AskRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=10)
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)  # cap: scrypt cost grows with length

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalize_email(v)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class PasswordConfirm(BaseModel):
    password: str = Field(max_length=128)


class Session(BaseModel):
    token: str
    user: User


class ClaimResult(BaseModel):
    id: str
    text: str
    char_start: int | None
    char_end: int | None
    label: Label | Literal["not_a_claim"]
    confidence: float
    rationale: str
    citations: list[dict[str, Any]]
    cost_usd: float
    steps: int
    tool_calls: int
    latency_s: float
    error: str | None = None


class Totals(BaseModel):
    claims: int
    supported: int
    refuted: int
    not_enough_info: int
    not_a_claim: int  # sentences with no checkable statement: shown, never verified
    cost_usd: float
    latency_s: float  # wall time for the whole document (claims run in parallel)


class CheckResponse(BaseModel):
    claims: list[ClaimResult]
    totals: Totals
    skipped: int  # claims past MAX_CLAIMS, not checked


def _result(claim: Claim, verifier: Verifier) -> ClaimResult:
    error: str | None = None
    start = time.perf_counter()
    try:
        p = verifier.verify(claim)
    except FilingCheckError as e:  # abstain over failing the whole document
        log.warning("claim %s failed: %s", claim.id, e)
        error = type(e).__name__
        p = Prediction(
            claim_id=claim.id, label=Label.NOT_ENOUGH_INFO, confidence=0.0, rationale=str(e)
        )
    label, rationale = p.label, p.rationale
    if label is not Label.NOT_ENOUGH_INFO and not p.citations:
        # product rule: no citation, no Supported/Refuted
        label, rationale = Label.NOT_ENOUGH_INFO, f"no citation for {p.label.value}; {rationale}"
    latency = time.perf_counter() - start
    log.info("claim %s: %s in %.2fs, %d steps", claim.id, label.value, latency, p.steps)
    return ClaimResult(
        id=claim.id,
        text=claim.text,
        char_start=claim.char_start,
        char_end=claim.char_end,
        label=label,
        confidence=p.confidence,
        rationale=rationale,
        citations=[c.model_dump(mode="json", exclude_none=True) for c in p.citations],
        cost_usd=p.cost_usd,
        steps=p.steps,
        tool_calls=p.tool_calls,
        latency_s=round(latency, 3),
        error=error or p.error,
    )


def _not_a_claim(claim: Claim) -> ClaimResult:
    return ClaimResult(
        id=claim.id, text=claim.text, char_start=claim.char_start, char_end=claim.char_end,
        label="not_a_claim", confidence=0.0, rationale="", citations=[], cost_usd=0.0,
        steps=0, tool_calls=0, latency_s=0.0,
    )  # fmt: skip


def _totals(results: Sequence[ClaimResult], start: float, extra_cost: float = 0.0) -> Totals:
    count = {k: sum(r.label is k for r in results) for k in Label}
    not_claims = sum(r.label == "not_a_claim" for r in results)
    return Totals(
        claims=len(results) - not_claims,
        supported=count[Label.SUPPORTED],
        refuted=count[Label.REFUTED],
        not_enough_info=count[Label.NOT_ENOUGH_INFO],
        not_a_claim=not_claims,
        cost_usd=extra_cost + sum(r.cost_usd for r in results),
        latency_s=round(time.perf_counter() - start, 3),
    )


class RateLimiter:
    """Sliding window: at most `limit` requests per key in any WINDOW_S seconds."""

    # ponytail: per process, so N workers or N tasks allow N x limit; move the window to
    # Redis (INCR + EXPIRE) when the API runs on more than one process.
    def __init__(self, limit: int, clock: Callable[[], float]) -> None:
        self._limit, self._clock = limit, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str) -> int | None:
        """Records the request and returns None, or the seconds to wait if over the limit."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - WINDOW_S:
                hits.popleft()
            if len(hits) >= self._limit:
                return max(1, round(hits[0] + WINDOW_S - now))
            hits.append(now)
            return None


def create_app(
    provider: Callable[[], Verifier],
    *,
    api_keys: Iterable[str],
    rate_per_min: int = 10,
    workers: int = 4,
    clock: Callable[[], float] = time.monotonic,
    warm: bool = False,
    users: UserStore | None = None,
    login_per_min: int = 5,
    asker: Callable[[], FilingAsker] | None = None,
    history: HistoryStore | None = None,
    claim_filter: Callable[[], ClaimFilter] | None = None,
) -> FastAPI:
    """`warm` builds the verifier at startup (models loaded, Postgres checked) so the first
    request does not pay for it; startup then fails if a dependency is down.
    `users` turns on accounts: /v1/auth/* routes, and checks need a login session.
    `asker` adds /v1/ask (filing Q&A), built on first use, gated like checks.
    `history` (with `users`) saves each user's checks and questions: /v1/history, usage.
    `claim_filter` marks sentences with no checkable statement as not_a_claim; without it
    every sentence is checked."""
    keys = [k.encode() for k in api_keys if k]  # empty list: every check is refused
    limiter = RateLimiter(rate_per_min, clock)
    login_limiter = RateLimiter(login_per_min, clock)
    # one pool for the whole app caps concurrent claims (and DB connections, LLM calls)
    # across all requests, not per request
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="claim")

    @asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        if users is not None:
            await anyio.to_thread.run_sync(users.create_schema)
        if users is not None and history is not None:  # history rows reference users
            await anyio.to_thread.run_sync(history.create_schema)
        if warm:
            await anyio.to_thread.run_sync(verifier)
        yield
        pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="FilingCheck API", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ORIGINS,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )
    verifier = _lazy(provider)
    get_filter = _lazy(claim_filter) if claim_filter else None
    header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def service(key: str | None = Security(header)) -> str:
        given = (key or "").encode()
        # compare against every key so timing does not reveal which one matched
        if not any([secrets.compare_digest(given, k) for k in keys]):
            raise HTTPException(401, "missing or invalid API key")
        return key or ""

    def current_user(
        cred: HTTPAuthorizationCredentials | None = Security(_bearer),
        _: str = Depends(service),
    ) -> User:
        user = users.user_for_session(hash_token(cred.credentials)) if users and cred else None
        if user is None:
            raise HTTPException(401, "login required", headers={"WWW-Authenticate": "Bearer"})
        return user

    def limited(limiter: RateLimiter, bucket: str) -> None:
        wait = limiter.retry_after(bucket)
        if wait is not None:
            raise HTTPException(429, "rate limit exceeded", headers={"Retry-After": str(wait)})

    def authorised(
        key: str = Depends(service),
        cred: HTTPAuthorizationCredentials | None = Security(_bearer),
    ) -> User | None:
        # with accounts, the shared web key is not a budget: every user gets their own
        user = None if users is None else current_user(cred, key)
        limited(limiter, key if user is None else f"user:{user.id}")
        return user

    def record(user: User | None, kind: Literal["check", "ask"], **entry: Any) -> None:
        """Saves to the user's history. A failure is logged, never fails the request."""
        if user is None or history is None or users is None:
            return
        try:
            history.add(user.id, kind, **entry)
        except FilingCheckError as e:
            log.warning("history not saved for user %s: %s", user.id, e)

    def record_check(user: User | None, draft: str, response: CheckResponse) -> None:
        record(
            user, "check", title=_title(draft), summary=_check_summary(response.totals),
            request={"draft": draft}, result=response.model_dump(mode="json"),
            cost_usd=response.totals.cost_usd,
        )  # fmt: skip

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if users is not None:
        _add_auth_routes(app, users, service, current_user, lambda b: limited(login_limiter, b))
        if history is not None:
            _add_history_routes(app, history, current_user)

    def claims_for(req: CheckRequest) -> tuple[list[Claim], set[str], int, float]:
        """Sentences to show in document order, the ids of those that are not claims, how
        many claims were dropped by the cap, and the filter's cost."""
        if not req.draft.strip():
            raise HTTPException(422, "draft is empty")
        claims = split_draft(req.draft)
        if not claims:
            raise HTTPException(422, "no checkable sentences found in the draft")
        if get_filter is None:
            return claims[:MAX_CLAIMS], set(), max(0, len(claims) - MAX_CLAIMS), 0.0
        t = get_filter().triage(claims)
        keep = {c.id for c in t.checkable[:MAX_CLAIMS]} | {c.id for c in t.not_claims}
        skipped = max(0, len(t.checkable) - MAX_CLAIMS)
        return (
            [c for c in claims if c.id in keep],
            {c.id for c in t.not_claims},
            skipped,
            t.cost_usd,
        )

    if asker is not None:
        get_asker = _lazy(asker)

        @app.post("/v1/ask")
        def ask(req: AskRequest, user: User | None = Depends(authorised)) -> Answer:
            question, ticker = req.question.strip(), req.ticker.strip()
            if not question or not ticker:
                raise HTTPException(422, "ticker and question are required")
            try:
                answer = get_asker().ask(ticker, question)
            except ToolInputError as e:
                raise HTTPException(422, str(e)) from None
            except FilingCheckError as e:
                log.warning("ask failed: %s", e)
                raise HTTPException(503, "could not answer right now; try again") from None
            record(
                user, "ask", title=_title(f"{ticker.upper()}: {question}"),
                summary="Answered" if answer.grounded else "Not found in the filing",
                request={"ticker": ticker, "question": question},
                result=answer.model_dump(mode="json"), cost_usd=answer.cost_usd,
            )  # fmt: skip
            return answer

    # Sync endpoints: FastAPI runs them in a worker thread; claims run on `pool`, whose
    # threads each give the agent's anyio.run a fresh event loop.
    @app.post("/v1/check")
    def check(req: CheckRequest, user: User | None = Depends(authorised)) -> CheckResponse:
        start = time.perf_counter()
        claims, not_claims, skipped, filter_cost = claims_for(req)
        v = verifier()

        def one(c: Claim) -> ClaimResult:
            return _not_a_claim(c) if c.id in not_claims else _result(c, v)

        results = list(pool.map(one, claims))  # keeps document order
        totals = _totals(results, start, filter_cost)
        response = CheckResponse(claims=results, skipped=skipped, totals=totals)
        record_check(user, req.draft, response)
        return response

    @app.post("/v1/check/stream")
    def check_stream(
        req: CheckRequest, user: User | None = Depends(authorised)
    ) -> StreamingResponse:
        """NDJSON events: start (the claims), claim (one per verdict, in finish order,
        with its document index), done (totals)."""
        start = time.perf_counter()
        claims, not_claims, skipped, filter_cost = claims_for(req)
        v = verifier()

        def events() -> Iterator[str]:
            futures: dict[Future[ClaimResult], int] = {
                pool.submit(_result, c, v): i
                for i, c in enumerate(claims)
                if c.id not in not_claims
            }
            try:
                yield _line(type="start", skipped=skipped, claims=[
                    {"index": i, "id": c.id, "text": c.text} for i, c in enumerate(claims)
                ])  # fmt: skip
                done: dict[int, ClaimResult] = {}
                for i, c in enumerate(claims):
                    if c.id in not_claims:
                        done[i] = _not_a_claim(c)
                        yield _line(type="claim", index=i, result=done[i].model_dump())
                for f in as_completed(futures):
                    i = futures[f]
                    done[i] = f.result()
                    yield _line(type="claim", index=i, result=done[i].model_dump())
                results = [done[i] for i in sorted(done)]  # back in document order
                totals = _totals(results, start, filter_cost)
                yield _line(type="done", skipped=skipped, totals=totals.model_dump())
                record_check(
                    user, req.draft, CheckResponse(claims=results, totals=totals, skipped=skipped)
                )
            finally:
                # client went away: drop claims not yet started so they cost nothing
                for f in futures:
                    f.cancel()

        return StreamingResponse(events(), media_type="application/x-ndjson")

    return app


def _add_auth_routes(
    app: FastAPI,
    users: UserStore,
    service: Callable[..., str],
    current_user: Callable[..., User],
    login_limit: Callable[[str], None],
) -> None:
    def start_session(user: User) -> Session:
        token = new_session_token()
        users.create_session(user.id, hash_token(token), ttl_s=SESSION_TTL_S)
        return Session(token=token, user=user)

    @app.post("/v1/auth/signup", status_code=201, dependencies=[Depends(service)])
    def signup(c: Credentials) -> Session:
        try:
            user = users.create_user(c.email, hash_password(c.password))
        except EmailTakenError:
            raise HTTPException(409, "an account with this email already exists") from None
        return start_session(user)

    @app.post("/v1/auth/login", dependencies=[Depends(service)])
    def login(c: Credentials) -> Session:
        login_limit(f"login:{c.email}")  # slows password guessing on one account
        found = users.get_credentials(c.email)
        ok = verify_password(c.password, found[1] if found else _DUMMY_HASH)
        if not (found and ok):  # same answer, same work: no hint which part was wrong
            raise HTTPException(401, "invalid email or password")
        return start_session(found[0])

    @app.post("/v1/auth/logout", status_code=204, dependencies=[Depends(current_user)])
    def logout(cred: HTTPAuthorizationCredentials | None = Security(_bearer)) -> None:
        assert cred is not None  # current_user already refused requests without one
        users.delete_session(hash_token(cred.credentials))

    @app.get("/v1/auth/me")
    def me(user: User = Depends(current_user)) -> User:
        return user

    def confirm(user: User, password: str) -> None:
        login_limit(f"password:{user.id}")  # a stolen session cannot guess the password fast
        found = users.get_credentials(user.email)
        if not (found and verify_password(password, found[1])):
            raise HTTPException(403, "password is wrong")

    @app.post("/v1/auth/logout-all", status_code=204)
    def logout_all(user: User = Depends(current_user)) -> None:
        users.delete_sessions(user.id)

    @app.post("/v1/account/password", status_code=204)
    def change_password(
        body: PasswordChange,
        user: User = Depends(current_user),
        cred: HTTPAuthorizationCredentials | None = Security(_bearer),
    ) -> None:
        assert cred is not None
        confirm(user, body.current_password)
        users.set_password(user.id, hash_password(body.new_password))
        users.delete_sessions(user.id, keep=hash_token(cred.credentials))  # others signed out

    @app.post("/v1/account/delete", status_code=204)
    def delete_account(body: PasswordConfirm, user: User = Depends(current_user)) -> None:
        confirm(user, body.password)
        users.delete_user(user.id)  # sessions and history go with it


def _add_history_routes(
    app: FastAPI, history: HistoryStore, current_user: Callable[..., User]
) -> None:
    @app.get("/v1/history")
    def recent(
        limit: int = Query(50, ge=1, le=200), user: User = Depends(current_user)
    ) -> list[HistoryItem]:
        return history.recent(user.id, limit=limit)

    @app.get("/v1/history/{entry_id}")
    def entry(entry_id: int, user: User = Depends(current_user)) -> HistoryEntry:
        found = history.get(user.id, entry_id)
        if found is None:
            raise HTTPException(404, "no such history entry")
        return found

    @app.delete("/v1/history/{entry_id}", status_code=204)
    def delete(entry_id: int, user: User = Depends(current_user)) -> None:
        if not history.delete(user.id, entry_id):
            raise HTTPException(404, "no such history entry")

    @app.delete("/v1/history")
    def clear(user: User = Depends(current_user)) -> dict[str, int]:
        return {"deleted": history.clear(user.id)}

    @app.get("/v1/account/usage")
    def usage(user: User = Depends(current_user)) -> Usage:
        return history.usage(user.id, since=datetime.now(UTC).date().replace(day=1))


def _title(text: str, limit: int = 80) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _check_summary(t: Totals) -> str:
    counts = ((t.supported, "supported"), (t.refuted, "refuted"),
              (t.not_enough_info, "not enough info"), (t.not_a_claim, "not a claim"))  # fmt: skip
    parts = [f"{n} {name}" for n, name in counts if n]
    return f"{t.claims} claim{'s' * (t.claims != 1)}: " + ", ".join(parts)


def _lazy(build: Callable[[], T]) -> Callable[[], T]:
    """Build on first call, once, thread-safe."""
    lock = threading.Lock()
    built: list[T] = []

    def get() -> T:
        with lock:
            if not built:
                built.append(build())
            return built[0]

    return get


def _line(**event: Any) -> str:
    return json.dumps(event, default=str) + "\n"


def _default_verifier() -> Verifier:
    from filingcheck import bootstrap
    from filingcheck.config import get_settings

    s = get_settings()
    v = bootstrap.default_verifier_factory().create("filingcheck_agent", s)
    # the agent shares this embedder (one per model name); loading it and running one
    # encode here takes ~7 s off the first search
    bootstrap.build_embedder(s).embed(["warm-up"])
    return v


def _default_app() -> FastAPI:
    from filingcheck import bootstrap
    from filingcheck.adapters.storage.history import PostgresHistoryStore
    from filingcheck.adapters.storage.users import PostgresUserStore
    from filingcheck.config import get_settings

    s = get_settings()
    keys = s.api_keys.get_secret_value().split(",") if s.api_keys else []
    return create_app(
        _default_verifier,
        api_keys=[k.strip() for k in keys],
        rate_per_min=s.api_rate_per_min,
        workers=s.claim_workers,
        warm=True,
        # ponytail: a connection per auth lookup; share the verifier's pool if logins grow
        users=PostgresUserStore(s.database_url),
        asker=lambda: bootstrap.build_asker(s),
        history=PostgresHistoryStore(s.database_url),
        claim_filter=lambda: bootstrap.build_claim_filter(s),
    )


app = _default_app()
