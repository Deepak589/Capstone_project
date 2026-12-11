import json

import httpx
import pytest

from filingcheck.adapters.embedding.http import HttpEmbedder
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.ports import Embedder

MODEL = "BAAI/bge-m3"


def service(reply_model: str = MODEL, status: int = 200, drop_one: bool = False):  # type: ignore[no-untyped-def]
    calls: list[list[str]] = []

    def handle(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/embed"
        texts = json.loads(req.content)["texts"]
        calls.append(texts)
        vectors = [[float(len(t)), 0.0] for t in texts]
        if drop_one:
            vectors = vectors[:-1]
        return httpx.Response(status, json={"model": reply_model, "vectors": vectors})

    return httpx.MockTransport(handle), calls


def make(transport: httpx.MockTransport, **kw: object) -> HttpEmbedder:
    return HttpEmbedder("http://embed:8001", MODEL, transport=transport, **kw)  # type: ignore[arg-type]


def test_implements_the_port_and_reports_its_model_name() -> None:
    t, _ = service()
    e = make(t)
    assert isinstance(e, Embedder)
    assert e.model_name == MODEL  # chunk_store records this per chunk


def test_returns_one_vector_per_text_in_order() -> None:
    t, _ = service()
    assert make(t).embed(["a", "bbb"]) == [[1.0, 0.0], [3.0, 0.0]]


def test_empty_input_makes_no_request() -> None:
    t, calls = service()
    assert make(t).embed([]) == [] and calls == []


def test_large_inputs_are_sent_in_batches() -> None:
    t, calls = service()
    out = make(t, batch_size=2).embed(["a", "b", "c", "d", "e"])
    assert [len(c) for c in calls] == [2, 2, 1]
    assert len(out) == 5


def test_a_service_running_another_model_is_refused() -> None:
    # vectors from another model would silently wreck search against stored chunks
    t, _ = service(reply_model="other/model")
    with pytest.raises(ExternalServiceError, match="other/model") as e:
        make(t).embed(["a"])
    assert not e.value.retryable


def test_wrong_vector_count_is_an_error() -> None:
    t, _ = service(drop_one=True)
    with pytest.raises(ExternalServiceError):
        make(t).embed(["a", "b"])


def test_server_errors_are_retryable_domain_errors() -> None:
    t, _ = service(status=503)
    with pytest.raises(ExternalServiceError) as e:
        make(t).embed(["a"])
    assert e.value.retryable and e.value.service == "embedder"


def test_unreachable_service_is_a_retryable_domain_error() -> None:
    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(ExternalServiceError) as e:
        make(httpx.MockTransport(down)).embed(["a"])
    assert e.value.retryable


def test_non_json_reply_is_a_domain_error() -> None:
    t = httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))
    with pytest.raises(ExternalServiceError):
        make(t).embed(["a"])
