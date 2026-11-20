from pathlib import Path

import pytest

from filingcheck.adapters.sec.decorators import CachedFetcher
from filingcheck.domain.errors import SourceUnavailableError
from tests.fakes import FakeClock, RecordingFetcher


def test_second_call_served_from_cache(tmp_path: Path) -> None:
    inner = RecordingFetcher({"u": {"v": 1}})
    cached = CachedFetcher(inner, cache_dir=tmp_path)
    assert cached.get_json("u") == {"v": 1}
    assert cached.get_json("u") == {"v": 1}
    assert inner.urls == ["u"]


def test_expired_entry_is_refetched(tmp_path: Path) -> None:
    clock = FakeClock()
    inner = RecordingFetcher({"u": {"v": 1}})
    cached = CachedFetcher(inner, cache_dir=tmp_path, ttl_s=60, clock=clock.now)
    cached.get_json("u")
    clock.advance(61)
    cached.get_json("u")
    assert inner.urls == ["u", "u"]


def test_corrupt_cache_file_is_ignored(tmp_path: Path) -> None:
    inner = RecordingFetcher({"u": {"v": 1}})
    cached = CachedFetcher(inner, cache_dir=tmp_path)
    cached.get_json("u")
    for f in tmp_path.glob("*.json"):
        f.write_text("{broken")
    assert cached.get_json("u") == {"v": 1}
    assert inner.urls == ["u", "u"]


def test_errors_are_not_cached(tmp_path: Path) -> None:
    inner = RecordingFetcher(fail_first=1)
    cached = CachedFetcher(inner, cache_dir=tmp_path)
    with pytest.raises(SourceUnavailableError):
        cached.get_json("u")
    assert not list(tmp_path.glob("*.json"))  # failure left nothing on disk
    assert cached.get_json("u") == {}
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_text_is_cached_compressed(tmp_path: Path) -> None:
    html = "<p>" + "risk " * 1000 + "</p>"
    inner = RecordingFetcher(texts={"u": html})
    cached = CachedFetcher(inner, cache_dir=tmp_path)
    assert cached.get_text("u") == html
    assert cached.get_text("u") == html
    assert inner.urls == ["u"]
    (f,) = tmp_path.glob("*.html.gz")
    assert f.stat().st_size < len(html) / 10
