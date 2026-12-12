"""/v1/ask: filing Q&A behind the same API key, login and rate limit as checks."""

from datetime import date

from fastapi.testclient import TestClient

from filingcheck.api.app import create_app
from filingcheck.application.ask import Answer, FilingInfo
from filingcheck.domain.errors import ExternalServiceError, ToolInputError
from tests.fakes import FakeUserStore
from tests.unit.api.test_app import KEY, StubVerifier
from tests.unit.api.test_auth import _nei, bearer, signup

INFO = FilingInfo(
    form="10-Q", accession="acc", fiscal_year=2026, fiscal_period="Q3",
    period_end=date(2026, 6, 27), filed=date(2026, 7, 31),
)  # fmt: skip


class StubAsker:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.seen: list[tuple[str, str]] = []

    def ask(self, ticker: str, question: str) -> Answer:
        self.seen.append((ticker, question))
        if self.error:
            raise self.error
        return Answer(answer="Revenue was $94.0 billion.", grounded=True, filing=INFO, sources=[])


def make(asker: StubAsker, **kw: object) -> TestClient:
    app = create_app(
        lambda: StubVerifier(_nei),
        api_keys=[KEY],
        asker=lambda: asker,
        **kw,  # type: ignore[arg-type]
    )
    return TestClient(app, headers={"X-API-Key": KEY})


def test_ask_returns_the_answer_and_filing() -> None:
    asker = StubAsker()
    body = make(asker).post("/v1/ask", json={"ticker": " aapl ", "question": " revenue? "}).json()
    assert body["answer"] == "Revenue was $94.0 billion." and body["filing"]["form"] == "10-Q"
    assert asker.seen == [("aapl", "revenue?")]


def test_ask_validates_input() -> None:
    c = make(StubAsker())
    assert c.post("/v1/ask", json={"ticker": "AAPL", "question": "   "}).status_code == 422
    assert c.post("/v1/ask", json={"ticker": "AAPL", "question": "x" * 501}).status_code == 422
    assert c.post("/v1/ask", json={"ticker": "", "question": "q"}).status_code == 422


def test_unknown_company_is_422_and_service_failure_is_503() -> None:
    r = make(StubAsker(ToolInputError("unknown company 'ZZZ'"))).post(
        "/v1/ask", json={"ticker": "ZZZ", "question": "q"}
    )
    assert r.status_code == 422 and "unknown company" in r.json()["detail"]
    r = make(StubAsker(ExternalServiceError("down", service="llm"))).post(
        "/v1/ask", json={"ticker": "AAPL", "question": "q"}
    )
    assert r.status_code == 503


def test_ask_needs_api_key_and_login_and_is_rate_limited() -> None:
    store = FakeUserStore()
    c = make(StubAsker(), users=store, rate_per_min=1)
    body = {"ticker": "AAPL", "question": "q"}
    assert c.post("/v1/ask", json=body, headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.post("/v1/ask", json=body).status_code == 401  # no login session
    h = bearer(signup(c))
    assert c.post("/v1/ask", json=body, headers=h).status_code == 200
    assert c.post("/v1/ask", json=body, headers=h).status_code == 429


def test_no_asker_means_no_route() -> None:
    app = create_app(lambda: StubVerifier(_nei), api_keys=[KEY])  # type: ignore[arg-type]
    c = TestClient(app, headers={"X-API-Key": KEY})
    assert c.post("/v1/ask", json={"ticker": "AAPL", "question": "q"}).status_code == 404


def test_asker_is_built_once_on_first_use() -> None:
    built: list[int] = []

    def provider() -> StubAsker:
        built.append(1)
        return StubAsker()

    app = create_app(lambda: StubVerifier(_nei), api_keys=[KEY], asker=provider)  # type: ignore[arg-type]
    c = TestClient(app, headers={"X-API-Key": KEY})
    assert built == []
    for _ in range(2):
        c.post("/v1/ask", json={"ticker": "AAPL", "question": "q"})
    assert built == [1]
