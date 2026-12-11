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
from typing import Any

import anyio
from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

from filingcheck.application.split_draft import split_draft
from filingcheck.domain.accounts import (
    User,
    hash_password,
    hash_token,
    new_session_token,
    normalize_email,
    verify_password,
)
from filingcheck.domain.errors import EmailTakenError, FilingCheckError
from filingcheck.domain.models import Claim, Label, Prediction
from filingcheck.domain.ports import UserStore, Verifier

log = logging.getLogger(__name__)

MAX_DRAFT_CHARS = 5000
MAX_CLAIMS = 10  # bounds spend per request: max_cost_per_claim_usd x MAX_CLAIMS
ORIGINS = ["http://localhost:3001", "http://127.0.0.1:3001"]
WINDOW_S = 60.0
SESSION_TTL_S = 7 * 24 * 3600
_DUMMY_HASH = hash_password("timing-equaliser")  # unknown email costs the same as a wrong pw
_bearer = HTTPBearer(auto_error=False)  # login session: `Authorization: Bearer <token>`


class CheckRequest(BaseModel):
    draft: str = Field(min_length=1, max_length=MAX_DRAFT_CHARS)


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)  # cap: scrypt cost grows with length

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalize_email(v)


class Session(BaseModel):
    token: str
    user: User


class ClaimResult(BaseModel):
    id: str
    text: str
    char_start: int | None
    char_end: int | None
    label: Label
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


def _totals(results: Sequence[ClaimResult], start: float) -> Totals:
    count = {k: sum(r.label is k for r in results) for k in Label}
    return Totals(
        claims=len(results),
        supported=count[Label.SUPPORTED],
        refuted=count[Label.REFUTED],
        not_enough_info=count[Label.NOT_ENOUGH_INFO],
        cost_usd=sum(r.cost_usd for r in results),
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
) -> FastAPI:
    """`warm` builds the verifier at startup (models loaded, Postgres checked) so the first
    request does not pay for it; startup then fails if a dependency is down.
    `users` turns on accounts: /v1/auth/* routes, and checks need a login session."""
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
        if warm:
            await anyio.to_thread.run_sync(verifier)
        yield
        pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="FilingCheck API", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST"], allow_headers=["*"]
    )
    lock = threading.Lock()
    built: list[Verifier] = []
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
    ) -> None:
        # with accounts, the shared web key is not a budget: every user gets their own
        bucket = key if users is None else f"user:{current_user(cred, key).id}"
        limited(limiter, bucket)

    def verifier() -> Verifier:
        with lock:
            if not built:
                built.append(provider())
            return built[0]

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if users is not None:
        _add_auth_routes(app, users, service, current_user, lambda b: limited(login_limiter, b))

    def claims_for(req: CheckRequest) -> tuple[list[Claim], int]:
        if not req.draft.strip():
            raise HTTPException(422, "draft is empty")
        claims = split_draft(req.draft)
        if not claims:
            raise HTTPException(422, "no checkable sentences found in the draft")
        return claims[:MAX_CLAIMS], max(0, len(claims) - MAX_CLAIMS)

    # Sync endpoints: FastAPI runs them in a worker thread; claims run on `pool`, whose
    # threads each give the agent's anyio.run a fresh event loop.
    @app.post("/v1/check", dependencies=[Depends(authorised)])
    def check(req: CheckRequest) -> CheckResponse:
        start = time.perf_counter()
        claims, skipped = claims_for(req)
        v = verifier()
        results = list(pool.map(lambda c: _result(c, v), claims))  # keeps document order
        return CheckResponse(claims=results, skipped=skipped, totals=_totals(results, start))

    @app.post("/v1/check/stream", dependencies=[Depends(authorised)])
    def check_stream(req: CheckRequest) -> StreamingResponse:
        """NDJSON events: start (the claims), claim (one per verdict, in finish order,
        with its document index), done (totals)."""
        start = time.perf_counter()
        claims, skipped = claims_for(req)
        v = verifier()

        def events() -> Iterator[str]:
            futures: dict[Future[ClaimResult], int] = {
                pool.submit(_result, c, v): i for i, c in enumerate(claims)
            }
            try:
                yield _line(type="start", skipped=skipped, claims=[
                    {"index": i, "id": c.id, "text": c.text} for i, c in enumerate(claims)
                ])  # fmt: skip
                results: list[ClaimResult] = []
                for f in as_completed(futures):
                    results.append(f.result())
                    yield _line(type="claim", index=futures[f], result=results[-1].model_dump())
                totals = _totals(results, start).model_dump()
                yield _line(type="done", skipped=skipped, totals=totals)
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
    )


app = _default_app()
