from datetime import date

from filingcheck.adapters.sec.endpoints import companyfacts_url, submissions_url
from filingcheck.adapters.sec.filings import SecFilingSource
from filingcheck.domain.models import FiscalPeriod
from tests.fakes import RecordingFetcher

CIK = "19617"


def _recent(*rows: tuple[str, str, str, str, str]) -> dict[str, object]:
    return {
        "accessionNumber": [r[0] for r in rows],
        "form": [r[1] for r in rows],
        "filingDate": [r[2] for r in rows],
        "reportDate": [r[3] for r in rows],
        "primaryDocument": [r[4] for r in rows],
    }


def _entry(accn: str, fy: int, fp: str) -> dict[str, object]:
    return {"accn": accn, "fy": fy, "fp": fp, "end": "2026-01-01", "val": 1, "form": "10-Q"}


FACTS = {
    "cik": 19617,
    "facts": {
        "us-gaap": {
            "Assets": {
                "units": {
                    "USD": [
                        _entry("0000019617-26-000010", 2026, "Q1"),
                        _entry("0000019617-26-000002", 2025, "FY"),
                        _entry("0000019617-24-000050", 2024, "Q2"),
                    ]
                }
            }
        },
        "dei": {
            "EntityCommonStockSharesOutstanding": {
                "units": {"shares": [_entry("0000019617-25-000040", 2025, "Q3")]}
            }
        },
    },
}
PAGE_URL = "https://data.sec.gov/submissions/CIK0000019617-submissions-001.json"
SUBMISSIONS = {
    "filings": {
        "recent": _recent(
            ("0000019617-26-000010", "10-Q", "2026-05-01", "2026-03-31", "jpm-20260331.htm"),
            ("0000019617-26-000009", "8-K", "2026-04-14", "", "ex99.htm"),
            ("0000019617-26-000002", "10-K", "2026-02-13", "2025-12-31", "jpm-20251231.htm"),
            ("0000019617-26-000001", "10-K/A", "2026-02-20", "2025-12-31", "a.htm"),
            ("0000019617-25-000099", "10-Q", "2025-11-01", "2025-09-30", "nofacts.htm"),
        ),
        "files": [
            {
                "name": "CIK0000019617-submissions-001.json",
                "filingFrom": "2025-01-01",
                "filingTo": "2025-10-31",
            },
            {
                "name": "CIK0000019617-submissions-002.json",
                "filingFrom": "2023-01-01",
                "filingTo": "2024-12-31",
            },
        ],
    }
}
PAGE = _recent(
    ("0000019617-25-000040", "10-Q", "2025-10-30", "2025-09-30", "jpm-20250930.htm"),
)


def _source() -> tuple[SecFilingSource, RecordingFetcher]:
    fetcher = RecordingFetcher(
        {
            submissions_url(CIK): SUBMISSIONS,
            companyfacts_url(CIK): FACTS,
            PAGE_URL: PAGE,
        }
    )
    return SecFilingSource(fetcher), fetcher


def test_lists_10k_and_10q_with_fiscal_period_from_companyfacts() -> None:
    source, fetcher = _source()
    filings = source.list_filings(CIK, since=date(2025, 6, 1), ticker="JPM")
    assert [(f.accession, f.form, f.fiscal_year, f.fiscal_period) for f in filings] == [
        ("0000019617-26-000010", "10-Q", 2026, FiscalPeriod.Q1),
        ("0000019617-26-000002", "10-K", 2025, FiscalPeriod.FY),
        ("0000019617-25-000040", "10-Q", 2025, FiscalPeriod.Q3),  # from an older page
    ]
    f = filings[1]
    assert (f.cik, f.ticker, f.filed, f.period_end) == (
        "0000019617",
        "JPM",
        date(2026, 2, 13),
        date(2025, 12, 31),
    )
    assert f.url == (
        "https://www.sec.gov/Archives/edgar/data/19617/000001961726000002/jpm-20251231.htm"
    )
    # pages entirely before `since` are never fetched
    assert "CIK0000019617-submissions-002.json" not in " ".join(fetcher.urls)


def test_filings_before_since_are_dropped() -> None:
    source, _ = _source()
    filings = source.list_filings(CIK, since=date(2026, 3, 1))
    assert [f.accession for f in filings] == ["0000019617-26-000010"]


def test_filing_without_xbrl_fiscal_period_is_skipped() -> None:
    # no companyfacts entry -> no reliable fiscal period -> can't be filtered safely
    source, _ = _source()
    filings = source.list_filings(CIK, since=date(2025, 6, 1))
    assert "0000019617-25-000099" not in [f.accession for f in filings]
