"""Accounts on the API: sign-up, login, logout, and checks gated on a login session."""

from fastapi.testclient import TestClient

from filingcheck.api.app import create_app
from filingcheck.domain.accounts import hash_token
from filingcheck.domain.models import Claim, Label, Prediction
from tests.fakes import FakeUserStore
from tests.unit.api.test_app import DRAFT, KEY, StubVerifier

CREDS = {"email": "Ana@Example.com", "password": "long enough pw"}


def _nei(c: Claim) -> Prediction:
    return Prediction(claim_id=c.id, label=Label.NOT_ENOUGH_INFO, confidence=0.0)


def make(store: FakeUserStore | None = None, **kw: object) -> tuple[TestClient, FakeUserStore]:
    store = store or FakeUserStore()
    app = create_app(lambda: StubVerifier(_nei), api_keys=[KEY], users=store, **kw)  # type: ignore[arg-type]
    return TestClient(app, headers={"X-API-Key": KEY}), store


def signup(c: TestClient, creds: dict[str, str] = CREDS) -> str:
    r = c.post("/v1/auth/signup", json=creds)
    assert r.status_code == 201, r.text
    return str(r.json()["token"])


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_signup_stores_a_normalised_email_and_only_hashes() -> None:
    c, store = make()
    token = signup(c)
    user, pw_hash = store.users["ana@example.com"]
    assert pw_hash.startswith("scrypt$") and CREDS["password"] not in pw_hash
    assert token not in store.sessions and hash_token(token) in store.sessions
    assert c.get("/v1/auth/me", headers=bearer(token)).json() == {
        "id": user.id,
        "email": "ana@example.com",
    }


def test_duplicate_signup_is_409() -> None:
    c, _ = make()
    signup(c)
    other_case = {**CREDS, "email": "ANA@example.com"}
    assert c.post("/v1/auth/signup", json=other_case).status_code == 409


def test_signup_rejects_bad_email_and_short_password() -> None:
    c, store = make()
    assert c.post("/v1/auth/signup", json={**CREDS, "email": "nope"}).status_code == 422
    assert c.post("/v1/auth/signup", json={**CREDS, "password": "short"}).status_code == 422
    assert c.post("/v1/auth/signup", json={**CREDS, "password": "x" * 200}).status_code == 422
    assert store.users == {}


def test_login_works_and_failures_do_not_say_which_part_was_wrong() -> None:
    c, _ = make()
    signup(c)
    ok = c.post("/v1/auth/login", json={**CREDS, "email": "ana@example.com"})
    assert ok.status_code == 200 and ok.json()["user"]["email"] == "ana@example.com"
    wrong_pw = c.post("/v1/auth/login", json={**CREDS, "password": "wrong password"})
    no_user = c.post("/v1/auth/login", json={**CREDS, "email": "bob@example.com"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


def test_auth_endpoints_need_the_service_api_key() -> None:
    c, _ = make()
    assert c.post("/v1/auth/signup", json=CREDS, headers={"X-API-Key": "bad"}).status_code == 401


def test_check_needs_a_login_session_when_accounts_are_on() -> None:
    c, _ = make()
    assert c.post("/v1/check", json={"draft": DRAFT}).status_code == 401
    assert c.post("/v1/check/stream", json={"draft": DRAFT}).status_code == 401
    bad = c.post("/v1/check", json={"draft": DRAFT}, headers=bearer("forged"))
    assert bad.status_code == 401
    ok = c.post("/v1/check", json={"draft": DRAFT}, headers=bearer(signup(c)))
    assert ok.status_code == 200


def test_logout_revokes_the_session() -> None:
    c, _ = make()
    token = signup(c)
    assert c.post("/v1/auth/logout", headers=bearer(token)).status_code == 204
    assert c.get("/v1/auth/me", headers=bearer(token)).status_code == 401
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=bearer(token)).status_code == 401


def test_check_rate_limit_is_per_user_not_per_shared_web_key() -> None:
    c, _ = make(rate_per_min=1)
    ana = signup(c)
    bob = signup(c, {**CREDS, "email": "bob@example.com"})
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=bearer(ana)).status_code == 200
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=bearer(ana)).status_code == 429
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=bearer(bob)).status_code == 200


def test_login_attempts_are_rate_limited_per_email() -> None:
    now = [1000.0]
    c, _ = make(login_per_min=2, clock=lambda: now[0])
    signup(c)
    wrong = {**CREDS, "password": "wrong password"}
    assert [c.post("/v1/auth/login", json=wrong).status_code for _ in range(2)] == [401, 401]
    blocked = c.post("/v1/auth/login", json=CREDS)  # even the right password waits
    assert blocked.status_code == 429 and "retry-after" in blocked.headers
    now[0] += 61
    assert c.post("/v1/auth/login", json=CREDS).status_code == 200


def test_startup_creates_the_user_tables() -> None:
    c, store = make()
    with c:
        assert store.schema_created
