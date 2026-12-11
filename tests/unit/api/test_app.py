import json
import threading
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from filingcheck.api.app import MAX_CLAIMS, MAX_DRAFT_CHARS, create_app
from filingcheck.domain.errors import FilingCheckError
from filingcheck.domain.models import Citation, CitationKind, Claim, Label, Prediction

XBRL = Citation(
    kind=CitationKind.XBRL,
    accession="0000320193-24-000123",
    concept="Revenues",
    value="94930000000",  # type: ignore[arg-type]
)


class StubVerifier:
    name = "stub"

    def __init__(self, answer: Callable[[Claim], Prediction]) -> None:
        self.answer = answer
        self.seen: list[Claim] = []

    def verify(self, claim: Claim) -> Prediction:
        self.seen.append(claim)
        return self.answer(claim)


def pred(claim: Claim, label: Label, cites: tuple[Citation, ...] = (), **kw: object) -> Prediction:
    return Prediction(claim_id=claim.id, label=label, confidence=0.9, citations=cites, **kw)  # type: ignore[arg-type]


KEY = "test-key"


def client_for(verifier: StubVerifier, **kw: object) -> TestClient:
    app = create_app(lambda: verifier, api_keys=[KEY], **kw)  # type: ignore[arg-type]
    return TestClient(app, headers={"X-API-Key": KEY})


DRAFT = "Apple reported revenue of $94.9 billion in fiscal 2024. Margins were strong."


def test_health_does_not_build_the_verifier() -> None:
    def boom() -> StubVerifier:
        raise AssertionError("verifier built on health check")

    app = create_app(boom, api_keys=[KEY])
    assert TestClient(app).get("/v1/health").json() == {"status": "ok"}


def test_check_returns_a_verdict_per_claim_with_citation() -> None:
    v = StubVerifier(lambda c: pred(c, Label.SUPPORTED, (XBRL,), cost_usd=0.01, steps=2))
    body = client_for(v).post("/v1/check", json={"draft": DRAFT}).json()
    assert len(body["claims"]) == 2
    first = body["claims"][0]
    assert first["label"] == "supported"
    assert first["citations"][0]["accession"] == "0000320193-24-000123"
    assert body["totals"] == {
        "claims": 2,
        "supported": 2,
        "refuted": 0,
        "not_enough_info": 0,
        "cost_usd": pytest.approx(0.02),
        "latency_s": pytest.approx(0, abs=1.0),
    }


def test_supported_without_citation_is_downgraded_to_not_enough_info() -> None:
    v = StubVerifier(lambda c: pred(c, Label.SUPPORTED))
    claim = client_for(v).post("/v1/check", json={"draft": DRAFT}).json()["claims"][0]
    assert claim["label"] == "not_enough_info"
    assert "no citation" in claim["rationale"]


def test_verifier_failure_abstains_instead_of_failing_the_request() -> None:
    def fail(c: Claim) -> Prediction:
        raise FilingCheckError("sec down")

    claim = (
        client_for(StubVerifier(fail)).post("/v1/check", json={"draft": DRAFT}).json()["claims"][0]
    )
    assert claim["label"] == "not_enough_info"
    assert claim["error"] == "FilingCheckError"


def test_empty_and_oversized_drafts_are_rejected() -> None:
    c = client_for(StubVerifier(lambda c: pred(c, Label.NOT_ENOUGH_INFO)))
    assert c.post("/v1/check", json={"draft": "   "}).status_code == 422
    assert c.post("/v1/check", json={"draft": "x" * (MAX_DRAFT_CHARS + 1)}).status_code == 422


def test_draft_with_no_checkable_claims_is_a_422() -> None:
    c = client_for(StubVerifier(lambda c: pred(c, Label.NOT_ENOUGH_INFO)))
    assert c.post("/v1/check", json={"draft": "Hi. Ok."}).status_code == 422


def test_claim_count_is_capped_to_bound_spend() -> None:
    v = StubVerifier(lambda c: pred(c, Label.NOT_ENOUGH_INFO))
    draft = " ".join(
        f"Company number {i} reported revenue of ${i} million in 2024."
        for i in range(MAX_CLAIMS + 5)
    )
    body = client_for(v).post("/v1/check", json={"draft": draft}).json()
    assert len(v.seen) == MAX_CLAIMS
    assert body["skipped"] == 5


def test_cors_allows_the_local_frontend_only() -> None:
    c = client_for(StubVerifier(lambda c: pred(c, Label.NOT_ENOUGH_INFO)))
    ok = c.options(
        "/v1/check",
        headers={"Origin": "http://localhost:3001", "Access-Control-Request-Method": "POST"},
    )
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3001"
    bad = c.options(
        "/v1/check",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in bad.headers


# authentication ---------------------------------------------------------------------------


def _nei(c: Claim) -> Prediction:
    return pred(c, Label.NOT_ENOUGH_INFO)


def test_check_without_a_valid_api_key_is_401_and_never_builds_the_verifier() -> None:
    def boom() -> StubVerifier:
        raise AssertionError("verifier built for an unauthenticated request")

    c = TestClient(create_app(boom, api_keys=[KEY]))
    assert c.post("/v1/check", json={"draft": DRAFT}).status_code == 401
    bad = {"X-API-Key": "wrong"}
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=bad).status_code == 401
    assert c.post("/v1/check/stream", json={"draft": DRAFT}, headers=bad).status_code == 401


def test_no_configured_keys_means_every_check_is_refused() -> None:
    c = TestClient(create_app(lambda: StubVerifier(_nei), api_keys=[]))
    assert c.post("/v1/check", json={"draft": DRAFT}, headers={"X-API-Key": ""}).status_code == 401


def test_cors_preflight_is_not_blocked_by_auth() -> None:
    c = TestClient(create_app(lambda: StubVerifier(_nei), api_keys=[KEY]))
    r = c.options(
        "/v1/check",
        headers={"Origin": "http://localhost:3001", "Access-Control-Request-Method": "POST"},
    )
    assert r.status_code == 200


# rate limit -------------------------------------------------------------------------------


def test_requests_over_the_per_key_limit_get_429_until_the_window_passes() -> None:
    now = [1000.0]
    app = create_app(
        lambda: StubVerifier(_nei), api_keys=[KEY, "other"], rate_per_min=2, clock=lambda: now[0]
    )
    c = TestClient(app, headers={"X-API-Key": KEY})
    assert [c.post("/v1/check", json={"draft": DRAFT}).status_code for _ in range(2)] == [200, 200]
    r = c.post("/v1/check", json={"draft": DRAFT})
    assert r.status_code == 429 and int(r.headers["retry-after"]) == 60
    # another key has its own budget
    other = c.post("/v1/check", json={"draft": DRAFT}, headers={"X-API-Key": "other"})
    assert other.status_code == 200
    now[0] += 60.5
    assert c.post("/v1/check", json={"draft": DRAFT}).status_code == 200


def test_rejected_drafts_still_count_against_the_limit() -> None:
    c = client_for(StubVerifier(_nei), rate_per_min=1)
    assert c.post("/v1/check", json={"draft": "   "}).status_code == 422
    assert c.post("/v1/check", json={"draft": DRAFT}).status_code == 429


# parallel claims --------------------------------------------------------------------------


def test_claims_run_in_parallel_and_come_back_in_document_order() -> None:
    barrier = threading.Barrier(2, timeout=5)  # deadlocks (BrokenBarrierError) if sequential

    def answer(c: Claim) -> Prediction:
        barrier.wait()
        return pred(c, Label.SUPPORTED, (XBRL,))

    body = client_for(StubVerifier(answer), workers=2).post("/v1/check", json={"draft": DRAFT})
    texts = [c["text"] for c in body.json()["claims"]]
    assert texts == [
        "Apple reported revenue of $94.9 billion in fiscal 2024.",
        "Margins were strong.",
    ]


def test_one_claim_failing_in_parallel_does_not_sink_the_others() -> None:
    def answer(c: Claim) -> Prediction:
        if "Margins" in c.text:
            raise FilingCheckError("boom")
        return pred(c, Label.SUPPORTED, (XBRL,))

    claims = client_for(StubVerifier(answer)).post("/v1/check", json={"draft": DRAFT}).json()
    labels = [c["label"] for c in claims["claims"]]
    assert labels == ["supported", "not_enough_info"]


# streaming --------------------------------------------------------------------------------


def _events(c: TestClient, draft: str) -> list[dict[str, object]]:
    r = c.post("/v1/check/stream", json={"draft": draft})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in r.text.splitlines() if line]


def test_stream_sends_start_then_one_event_per_claim_then_totals() -> None:
    v = StubVerifier(lambda c: pred(c, Label.SUPPORTED, (XBRL,), cost_usd=0.01))
    events = _events(client_for(v), DRAFT)
    start, *claims, done = events
    assert start["type"] == "start"
    assert [c["text"] for c in start["claims"]] == [  # type: ignore[union-attr]
        "Apple reported revenue of $94.9 billion in fiscal 2024.",
        "Margins were strong.",
    ]
    assert sorted(e["index"] for e in claims) == [0, 1]  # type: ignore[type-var]
    assert all(e["type"] == "claim" for e in claims)
    assert claims[0]["result"]["label"] == "supported"  # type: ignore[index]
    assert done["type"] == "done"
    assert done["totals"]["supported"] == 2 and done["skipped"] == 0  # type: ignore[index]


def test_stream_applies_the_no_citation_guard() -> None:
    events = _events(client_for(StubVerifier(lambda c: pred(c, Label.REFUTED))), DRAFT)
    results = [e["result"] for e in events if e["type"] == "claim"]
    assert {r["label"] for r in results} == {"not_enough_info"}  # type: ignore[index]


def test_stream_rejects_bad_drafts_before_streaming() -> None:
    c = client_for(StubVerifier(_nei))
    assert c.post("/v1/check/stream", json={"draft": "Hi. Ok."}).status_code == 422


def test_each_claim_and_the_document_report_latency() -> None:
    import time

    def slow(c: Claim) -> Prediction:
        time.sleep(0.02)
        return pred(c, Label.SUPPORTED, (XBRL,))

    body = client_for(StubVerifier(slow)).post("/v1/check", json={"draft": DRAFT}).json()
    assert all(c["latency_s"] >= 0.02 for c in body["claims"])
    assert body["totals"]["latency_s"] >= 0.02


def test_warm_app_builds_the_verifier_at_startup_not_on_first_request() -> None:
    built: list[int] = []

    def provider() -> StubVerifier:
        built.append(1)
        return StubVerifier(lambda c: pred(c, Label.NOT_ENOUGH_INFO))

    app = create_app(provider, api_keys=[KEY], warm=True)
    with TestClient(app, headers={"X-API-Key": KEY}) as client:
        assert built == [1]
        client.post("/v1/check", json={"draft": DRAFT})
    assert built == [1]


def test_default_verifier_warms_the_shared_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    import filingcheck.bootstrap as boot
    from filingcheck.api import app as api

    embedded: list[list[str]] = []

    class Emb:
        def embed(self, texts: list[str]) -> list[list[float]]:
            embedded.append(texts)
            return [[0.0]]

    class Factory:
        def create(self, name: str, settings: object) -> StubVerifier:
            return StubVerifier(lambda c: pred(c, Label.NOT_ENOUGH_INFO))

    monkeypatch.setattr(boot, "default_verifier_factory", lambda: Factory())
    monkeypatch.setattr(boot, "build_embedder", lambda settings: Emb())
    api._default_verifier()
    assert len(embedded) == 1
