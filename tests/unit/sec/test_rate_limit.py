import pytest

from filingcheck.adapters.sec.decorators import RateLimitedFetcher
from tests.fakes import FakeClock, RecordingFetcher


def test_requests_are_spaced_to_the_limit() -> None:
    clock = FakeClock()
    inner = RecordingFetcher()
    limited = RateLimitedFetcher(inner, max_per_second=5, clock=clock.now, sleep=clock.sleep)
    for i in range(3):
        limited.get_json(f"u{i}")
    assert inner.urls == ["u0", "u1", "u2"]
    assert clock.sleeps == pytest.approx([0.2, 0.2])  # 1 / 5 seconds between calls


def test_no_sleep_when_calls_are_already_slow() -> None:
    clock = FakeClock()
    limited = RateLimitedFetcher(
        RecordingFetcher(), max_per_second=5, clock=clock.now, sleep=clock.sleep
    )
    limited.get_json("a")
    clock.advance(1.0)
    limited.get_json("b")
    assert clock.sleeps == []


def test_sec_limit_enforced() -> None:
    with pytest.raises(ValueError, match="10"):
        RateLimitedFetcher(RecordingFetcher(), max_per_second=11)


def test_text_and_json_share_one_limit() -> None:
    clock = FakeClock()
    inner = RecordingFetcher(texts={"t": "x"})
    limited = RateLimitedFetcher(inner, max_per_second=5, clock=clock.now, sleep=clock.sleep)
    limited.get_json("j")
    assert limited.get_text("t") == "x"
    assert clock.sleeps == pytest.approx([0.2])
