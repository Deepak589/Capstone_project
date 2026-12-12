"""History and account routes: per-user history of checks and questions, usage, password
change, sign out everywhere, account deletion."""

import json
from typing import Any

from fastapi.testclient import TestClient

from filingcheck.api.app import create_app
from filingcheck.domain.accounts import verify_password
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.models import Claim, Label, Prediction
from tests.fakes import FakeHistoryStore, FakeUserStore
from tests.unit.api.test_app import DRAFT, KEY, XBRL, StubVerifier
from tests.unit.api.test_ask import StubAsker
from tests.unit.api.test_auth import CREDS, bearer, signup


def _supported(c: Claim) -> Prediction:
    return Prediction(
        claim_id=c.id, label=Label.SUPPORTED, confidence=0.9, citations=(XBRL,), cost_usd=0.01
    )


def make(
    history: FakeHistoryStore | None = None, **kw: Any
) -> tuple[TestClient, FakeUserStore, FakeHistoryStore, dict[str, str]]:
    users, history = FakeUserStore(), history or FakeHistoryStore()
    app = create_app(
        lambda: StubVerifier(_supported), api_keys=[KEY], users=users, history=history,
        asker=lambda: StubAsker(), **kw,
    )  # fmt: skip
    c = TestClient(app, headers={"X-API-Key": KEY})
    return c, users, history, bearer(signup(c))


def test_check_and_ask_are_saved_to_the_users_history() -> None:
    c, _, history, h = make()
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=h).status_code == 200
    assert c.post("/v1/ask", json={"ticker": "AAPL", "question": "revenue?"}, headers=h).is_success
    items = c.get("/v1/history", headers=h).json()
    assert [i["kind"] for i in items] == ["ask", "check"]  # newest first
    ask, check = items
    assert ask["title"] == "AAPL: revenue?" and ask["summary"] == "Answered"
    assert check["title"].startswith("Apple reported revenue")
    assert check["summary"] == "2 claims: 2 supported" and check["cost_usd"] == 0.02
    entry = c.get(f"/v1/history/{check['id']}", headers=h).json()
    assert entry["request"] == {"draft": DRAFT}
    assert [x["label"] for x in entry["result"]["claims"]] == ["supported", "supported"]


def test_streamed_check_is_saved_in_document_order() -> None:
    c, _, history, h = make()
    with c.stream("POST", "/v1/check/stream", json={"draft": DRAFT}, headers=h) as r:
        events = [json.loads(line) for line in r.iter_lines() if line]
    assert events[-1]["type"] == "done"
    (entry,) = history.entries
    texts = [x["text"] for x in entry.result["claims"]]
    assert texts == [e["text"] for e in events[0]["claims"]]
    assert entry.result["totals"]["supported"] == 2


def test_history_is_per_user_and_can_be_deleted() -> None:
    c, _, _, ana = make()
    bo = bearer(signup(c, {"email": "bo@example.com", "password": "long enough pw"}))
    c.post("/v1/check", json={"draft": DRAFT}, headers=ana)
    (item,) = c.get("/v1/history", headers=ana).json()
    assert c.get("/v1/history", headers=bo).json() == []
    assert c.get(f"/v1/history/{item['id']}", headers=bo).status_code == 404
    assert c.delete(f"/v1/history/{item['id']}", headers=bo).status_code == 404
    assert c.delete(f"/v1/history/{item['id']}", headers=ana).status_code == 204
    assert c.get("/v1/history", headers=ana).json() == []
    for _ in range(2):
        c.post("/v1/check", json={"draft": DRAFT}, headers=ana)
    assert c.delete("/v1/history", headers=ana).json() == {"deleted": 2}


def test_history_needs_login() -> None:
    c, _, _, _ = make()
    assert c.get("/v1/history").status_code == 401
    assert c.get("/v1/account/usage").status_code == 401


def test_a_failing_history_store_does_not_fail_the_check() -> None:
    class Broken(FakeHistoryStore):
        def add(self, *a: Any, **kw: Any) -> int:
            raise ExternalServiceError("db down", service="postgres")

    c, _, _, h = make(Broken())
    assert c.post("/v1/check", json={"draft": DRAFT}, headers=h).status_code == 200


def test_usage_counts_checks_questions_and_spend() -> None:
    c, _, _, h = make()
    c.post("/v1/check", json={"draft": DRAFT}, headers=h)
    c.post("/v1/ask", json={"ticker": "AAPL", "question": "q"}, headers=h)
    u = c.get("/v1/account/usage", headers=h).json()
    assert (u["checks"], u["questions"], u["cost_usd"]) == (1, 1, 0.02)
    assert u["since"].endswith("-01")  # this calendar month


def test_change_password_needs_the_current_one_and_ends_other_sessions() -> None:
    c, users, _, h = make()
    other = bearer(c.post("/v1/auth/login", json=CREDS).json()["token"])
    wrong = {"current_password": "not it at all", "new_password": "a new long pw"}
    assert c.post("/v1/account/password", json=wrong, headers=h).status_code == 403
    short = {"current_password": CREDS["password"], "new_password": "short"}
    assert c.post("/v1/account/password", json=short, headers=h).status_code == 422
    ok = {"current_password": CREDS["password"], "new_password": "a new long pw"}
    assert c.post("/v1/account/password", json=ok, headers=h).status_code == 204
    assert verify_password("a new long pw", users.users["ana@example.com"][1])
    assert c.get("/v1/auth/me", headers=h).status_code == 200  # this session stays
    assert c.get("/v1/auth/me", headers=other).status_code == 401


def test_sign_out_everywhere_ends_every_session() -> None:
    c, _, _, h = make()
    other = bearer(c.post("/v1/auth/login", json=CREDS).json()["token"])
    assert c.post("/v1/auth/logout-all", headers=h).status_code == 204
    assert c.get("/v1/auth/me", headers=h).status_code == 401
    assert c.get("/v1/auth/me", headers=other).status_code == 401


def test_delete_account_needs_the_password_and_removes_everything() -> None:
    c, users, history, h = make()
    c.post("/v1/check", json={"draft": DRAFT}, headers=h)
    assert (
        c.post("/v1/account/delete", json={"password": "wrong pw!"}, headers=h).status_code == 403
    )
    assert (
        c.post("/v1/account/delete", json={"password": CREDS["password"]}, headers=h).status_code
        == 204
    )
    assert users.deleted and "ana@example.com" not in users.users
    assert c.get("/v1/auth/me", headers=h).status_code == 401


def test_password_attempts_are_rate_limited() -> None:
    c, _, _, h = make(login_per_min=2)
    wrong = {"current_password": "not it at all", "new_password": "a new long pw"}
    codes = [c.post("/v1/account/password", json=wrong, headers=h).status_code for _ in range(3)]
    assert codes == [403, 403, 429]
