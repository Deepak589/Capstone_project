"""SecFactSource on the real fetcher stack, normalising a recorded real Apple
companyfacts file end to end (HTTP transport is in-process)."""

import json
from pathlib import Path

import httpx

from filingcheck.adapters.sec.endpoints import companyfacts_url
from filingcheck.adapters.sec.fact_source import SecFactSource
from filingcheck.bootstrap import build_sec_fetcher
from filingcheck.config import Settings
from filingcheck.domain.models import FiscalPeriod, Metric

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "aapl_companyfacts.json"


def test_facts_for_apple_end_to_end_and_second_call_hits_disk_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json=json.loads(FIXTURE.read_text()))

    settings = Settings(sec_user_agent="FilingCheck test@example.com", sec_max_rps=10)
    fetcher = build_sec_fetcher(
        settings, cache_dir=tmp_path, transport=httpx.MockTransport(handler), retry_delay_s=0
    )
    source = SecFactSource(fetcher)

    facts = source.get_facts("320193", Metric.REVENUE)
    fy = {f.period.fiscal_year: f for f in facts if f.period.fiscal_period is FiscalPeriod.FY}
    assert {2024, 2025} <= fy.keys()
    assert fy[2025].value > fy[2024].value

    source.get_facts("320193")
    assert calls == [companyfacts_url("320193")]
