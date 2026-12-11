from collections.abc import Sequence

from fastapi.testclient import TestClient

from filingcheck.api.embed_service import MAX_TEXTS, create_embed_app
from filingcheck.domain.errors import ExternalServiceError


class FakeEmbedder:
    model_name = "BAAI/bge-m3"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.fail:
            raise ExternalServiceError("boom", service="embedder")
        self.calls.append(list(texts))
        return [[float(len(t))] for t in texts]


def test_embeds_texts_and_names_its_model() -> None:
    c = TestClient(create_embed_app(FakeEmbedder()))
    r = c.post("/v1/embed", json={"texts": ["a", "bb"]})
    assert r.status_code == 200
    assert r.json() == {"model": "BAAI/bge-m3", "vectors": [[1.0], [2.0]]}


def test_rejects_empty_and_oversized_batches() -> None:
    emb = FakeEmbedder()
    c = TestClient(create_embed_app(emb))
    assert c.post("/v1/embed", json={"texts": []}).status_code == 422
    too_many = {"texts": ["x"] * (MAX_TEXTS + 1)}
    assert c.post("/v1/embed", json=too_many).status_code == 422
    assert emb.calls == []


def test_model_failure_is_503_so_callers_retry() -> None:
    c = TestClient(create_embed_app(FakeEmbedder(fail=True)))
    assert c.post("/v1/embed", json={"texts": ["a"]}).status_code == 503


def test_startup_loads_the_model_before_health_says_ready() -> None:
    emb = FakeEmbedder()
    with TestClient(create_embed_app(emb, warm=True)) as c:
        assert emb.calls == [["warm-up"]]
        assert c.get("/v1/health").json() == {"status": "ok", "model": "BAAI/bge-m3"}
