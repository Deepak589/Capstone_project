import json
import logging

from filingcheck.observability import JsonFormatter, request_context


def _format(record_msg: str) -> dict[str, object]:
    record = logging.LogRecord("filingcheck.test", logging.INFO, __file__, 1, record_msg, (), None)
    return json.loads(JsonFormatter().format(record))


def test_json_log_has_core_fields() -> None:
    out = _format("hello")
    assert out["msg"] == "hello"
    assert out["level"] == "INFO"
    assert out["logger"] == "filingcheck.test"


def test_request_id_is_attached_inside_context() -> None:
    with request_context("req-123"):
        assert _format("x")["request_id"] == "req-123"
    assert _format("x")["request_id"] is None
