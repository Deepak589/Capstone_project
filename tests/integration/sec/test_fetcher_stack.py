"""The real decorator stack (retry -> rate limit -> cache -> HTTP) wired by the
composition root, with a real on-disk cache and an in-process HTTP transport."""

from pathlib import Path

import httpx

from filingcheck.bootstrap import build_sec_fetcher
from filingcheck.config import Settings

URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"


def test_stack_fetches_caches_and_recovers(tmp_path: Path) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503)  # first attempt fails, retry recovers
        return httpx.Response(200, json={"entityName": "Apple Inc."})

    settings = Settings(sec_user_agent="FilingCheck test@example.com", sec_max_rps=10)
    fetcher = build_sec_fetcher(
        settings, cache_dir=tmp_path, transport=httpx.MockTransport(handler), retry_delay_s=0
    )
    assert fetcher.get_json(URL) == {"entityName": "Apple Inc."}
    assert fetcher.get_json(URL) == {"entityName": "Apple Inc."}  # from disk cache
    assert calls["n"] == 2
    assert len(list(tmp_path.glob("*.json"))) == 1
