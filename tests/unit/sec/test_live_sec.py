import pytest

from filingcheck.adapters.sec.endpoints import companyfacts_url
from filingcheck.bootstrap import build_sec_fetcher
from filingcheck.config import Settings


@pytest.mark.live
def test_apple_companyfacts_live(tmp_path) -> None:  # type: ignore[no-untyped-def]
    settings = Settings()
    if not settings.sec_user_agent.strip():
        pytest.skip("SEC_USER_AGENT not set")
    facts = build_sec_fetcher(settings, cache_dir=tmp_path).get_json(companyfacts_url(320193))
    assert facts["entityName"] == "Apple Inc."
    assert "us-gaap" in facts["facts"]  # type: ignore[operator]
