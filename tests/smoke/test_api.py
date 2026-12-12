from fastapi.testclient import TestClient

from filingcheck.api.app import app


def test_real_app_object_answers_health() -> None:
    assert TestClient(app).get("/v1/health").json() == {"status": "ok"}


def test_real_app_has_accounts_on_and_gates_checks() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    assert {"/v1/auth/signup", "/v1/auth/login", "/v1/auth/logout", "/v1/auth/me"} <= paths
    r = TestClient(app).post("/v1/check", json={"draft": "x"})
    assert r.status_code == 401


def test_embed_service_app_imports_without_loading_the_model() -> None:
    from filingcheck.api.embed_service import app as embed_app

    assert any(getattr(r, "path", "") == "/v1/embed" for r in embed_app.routes)


def test_real_app_has_filing_qa_behind_login() -> None:
    assert any(getattr(r, "path", "") == "/v1/ask" for r in app.routes)
    r = TestClient(app).post("/v1/ask", json={"ticker": "AAPL", "question": "revenue?"})
    assert r.status_code == 401
