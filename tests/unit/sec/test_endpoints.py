import pytest

from filingcheck.adapters.sec.endpoints import (
    COMPANY_TICKERS_URL,
    companyfacts_url,
    normalize_cik,
    submissions_url,
)
from filingcheck.domain.errors import ConfigurationError


def test_cik_is_padded() -> None:
    assert normalize_cik(320193) == "0000320193"
    assert normalize_cik("0000320193") == "0000320193"


@pytest.mark.parametrize("bad", ["", "abc", "12345678901", "-5"])
def test_bad_cik_rejected(bad: str) -> None:
    with pytest.raises(ConfigurationError):
        normalize_cik(bad)


def test_urls() -> None:
    assert COMPANY_TICKERS_URL == "https://www.sec.gov/files/company_tickers.json"
    assert submissions_url(320193) == "https://data.sec.gov/submissions/CIK0000320193.json"
    assert (
        companyfacts_url("320193")
        == "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
    )
