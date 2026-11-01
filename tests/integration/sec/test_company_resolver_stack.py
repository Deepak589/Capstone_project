"""SecCompanyResolver on the real fetcher stack (retry -> rate limit -> disk cache -> HTTP),
with an in-process HTTP transport serving the recorded ticker file."""

import json
from pathlib import Path

import httpx

from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL
from filingcheck.bootstrap import build_sec_fetcher
from filingcheck.config import Settings

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "company_tickers.json"


def test_resolves_through_stack_and_reuses_disk_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=json.loads(FIXTURE.read_text()))

    settings = Settings(sec_user_agent="FilingCheck test@example.com", sec_max_rps=10)

    def new_resolver() -> SecCompanyResolver:
        fetcher = build_sec_fetcher(
            settings, cache_dir=tmp_path, transport=httpx.MockTransport(handler), retry_delay_s=0
        )
        return SecCompanyResolver(fetcher)

    apple = new_resolver().resolve("aapl")
    assert apple is not None and apple.cik == "0000320193"

    # a fresh resolver (e.g. a new process) is served from the disk cache, not SEC
    assert new_resolver().resolve("BRK.B") is not None
    assert calls == [COMPANY_TICKERS_URL]
