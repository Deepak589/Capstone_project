import pytest

from filingcheck.adapters.sec.decorators import RetryingFetcher
from filingcheck.domain.errors import SourceUnavailableError
from tests.fakes import FakeClock, RecordingFetcher


def test_retries_retryable_errors_with_backoff() -> None:
    clock = FakeClock()
    inner = RecordingFetcher(fail_first=2)
    out = RetryingFetcher(inner, attempts=3, base_delay_s=0.5, sleep=clock.sleep).get_json("u")
    assert out == {}
    assert len(inner.urls) == 3
    assert clock.sleeps == [0.5, 1.0]


def test_gives_up_after_attempts() -> None:
    inner = RecordingFetcher(fail_first=5)
    with pytest.raises(SourceUnavailableError):
        RetryingFetcher(inner, attempts=3, sleep=FakeClock().sleep).get_json("u")
    assert len(inner.urls) == 3


def test_non_retryable_error_is_not_retried() -> None:
    inner = RecordingFetcher(fail_first=5, retryable=False)
    with pytest.raises(SourceUnavailableError):
        RetryingFetcher(inner, attempts=3, sleep=FakeClock().sleep).get_json("u")
    assert len(inner.urls) == 1


def test_text_fetch_is_retried_too() -> None:
    clock = FakeClock()
    inner = RecordingFetcher(texts={"u": "<p>hi</p>"}, fail_first=1)
    assert RetryingFetcher(inner, sleep=clock.sleep).get_text("u") == "<p>hi</p>"
    assert inner.urls == ["u", "u"]
