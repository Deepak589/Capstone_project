"""SEC EDGAR URLs. Pure functions; no I/O."""

from __future__ import annotations

from filingcheck.domain.errors import ConfigurationError

COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
ALLOWED_HOSTS = frozenset({"www.sec.gov", "data.sec.gov"})


def normalize_cik(cik: int | str) -> str:
    s = str(cik).strip()
    if not s.isdigit() or len(s) > 10:
        raise ConfigurationError(f"invalid CIK: {cik!r}")
    return s.zfill(10)


def submissions_url(cik: int | str) -> str:
    return f"https://data.sec.gov/submissions/CIK{normalize_cik(cik)}.json"


def companyfacts_url(cik: int | str) -> str:
    return f"https://data.sec.gov/api/xbrl/companyfacts/CIK{normalize_cik(cik)}.json"
