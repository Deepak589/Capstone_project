import httpx
import pytest

from filingcheck.adapters.sec.http_client import SecHttpClient
from filingcheck.domain.errors import ConfigurationError, SourceUnavailableError

URL = "https://data.sec.gov/submissions/CIK0000320193.json"
UA = "FilingCheck Deepak test@example.com"


def _client(handler: httpx.MockTransport) -> SecHttpClient:
    return SecHttpClient(user_agent=UA, transport=handler)


def test_returns_json_and_sends_user_agent() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, json={"cik": "320193"})

    assert _client(httpx.MockTransport(handler)).get_json(URL) == {"cik": "320193"}
    assert seen["ua"] == UA


def test_missing_user_agent_is_configuration_error() -> None:
    with pytest.raises(ConfigurationError, match="SEC_USER_AGENT"):
        SecHttpClient(user_agent="  ")


def test_only_sec_hosts_allowed() -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    with pytest.raises(ConfigurationError, match="not an allowed SEC host"):
        client.get_json("https://evil.example.com/x.json")


def test_404_is_not_retryable() -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(SourceUnavailableError) as exc:
        client.get_json(URL)
    assert not exc.value.retryable
    assert exc.value.service == "sec"


@pytest.mark.parametrize("status", [429, 500, 503])
def test_throttle_and_server_errors_are_retryable(status: int) -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(status)))
    with pytest.raises(SourceUnavailableError) as exc:
        client.get_json(URL)
    assert exc.value.retryable


def test_network_error_is_retryable_and_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(SourceUnavailableError) as exc:
        _client(httpx.MockTransport(handler)).get_json(URL)
    assert exc.value.retryable
    assert isinstance(exc.value.__cause__, httpx.ConnectError)


def test_non_json_body_is_source_error() -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(200, text="<html>")))
    with pytest.raises(SourceUnavailableError, match="not valid JSON"):
        client.get_json(URL)


def test_get_text_returns_the_document() -> None:
    doc = "https://www.sec.gov/Archives/edgar/data/320193/x/aapl-20260926.htm"
    client = _client(httpx.MockTransport(lambda r: httpx.Response(200, text="<p>10-K</p>")))
    assert client.get_text(doc) == "<p>10-K</p>"


def test_get_text_refuses_other_hosts() -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(200, text="x")))
    with pytest.raises(ConfigurationError):
        client.get_text("https://evil.example.com/a.htm")


def test_get_text_server_error_is_retryable() -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(SourceUnavailableError) as e:
        client.get_text("https://www.sec.gov/Archives/a.htm")
    assert e.value.retryable
