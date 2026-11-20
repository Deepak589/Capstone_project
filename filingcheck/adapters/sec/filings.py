"""Adapter: list a company's 10-K / 10-Q filings with the fiscal period each one reports.

Filing list and document name come from the submissions API. The fiscal year and period come
from companyfacts `fy`/`fp`, which are the filing's own DocumentFiscalYearFocus /
DocumentFiscalPeriodFocus: the same source the facts table uses, so a text chunk and an XBRL
fact for "Q2 fiscal 2024" always agree. A filing with no XBRL entry is skipped: without a
trusted fiscal period it can't be filtered safely. Amendments (10-K/A) are not ingested.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

from filingcheck.adapters.sec.endpoints import companyfacts_url, normalize_cik, submissions_url
from filingcheck.domain.models import FiscalPeriod
from filingcheck.domain.ports import JsonFetcher
from filingcheck.domain.retrieval import Filing

_PERIODS = {p.value: p for p in FiscalPeriod}


def _fiscal_by_accession(companyfacts: dict[str, Any]) -> dict[str, tuple[int, FiscalPeriod]]:
    votes: dict[str, Counter[tuple[int, FiscalPeriod]]] = {}
    for namespace in companyfacts.get("facts", {}).values():
        for concept in namespace.values():
            for entries in concept.get("units", {}).values():
                for e in entries:
                    fp = _PERIODS.get(e.get("fp") or "")
                    if fp is not None and isinstance(e.get("fy"), int):
                        votes.setdefault(e["accn"], Counter())[(e["fy"], fp)] += 1
    return {accn: c.most_common(1)[0][0] for accn, c in votes.items()}


def _rows(table: dict[str, Any]) -> list[dict[str, str]]:
    keys = ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument")
    return [
        dict(zip(keys, values, strict=True))
        for values in zip(*(table[k] for k in keys), strict=True)
    ]


class SecFilingSource:
    def __init__(self, fetcher: JsonFetcher, *, forms: tuple[str, ...] = ("10-K", "10-Q")) -> None:
        self._fetcher = fetcher
        self._forms = forms

    def list_filings(self, cik: str, *, since: date, ticker: str | None = None) -> list[Filing]:
        """Newest first; filed on or after `since`."""
        cik10 = normalize_cik(cik)
        subs = self._fetcher.get_json(submissions_url(cik10))
        rows = _rows(subs["filings"]["recent"])
        for page in subs["filings"].get("files", []):  # older pages, newest first
            if date.fromisoformat(page["filingTo"]) >= since:
                rows += _rows(
                    self._fetcher.get_json(f"https://data.sec.gov/submissions/{page['name']}")
                )
        fiscal = _fiscal_by_accession(self._fetcher.get_json(companyfacts_url(cik10)))

        out: list[Filing] = []
        for r in rows:
            accn = r["accessionNumber"]
            filed = date.fromisoformat(r["filingDate"])
            if r["form"] not in self._forms or filed < since or accn not in fiscal:
                continue
            fy, fp = fiscal[accn]
            out.append(
                Filing(
                    cik=cik10,
                    ticker=ticker,
                    form=r["form"],
                    accession=accn,
                    filed=filed,
                    fiscal_year=fy,
                    fiscal_period=fp,
                    period_end=date.fromisoformat(r["reportDate"]),
                    url=(
                        f"https://www.sec.gov/Archives/edgar/data/{int(cik10)}/"
                        f"{accn.replace('-', '')}/{r['primaryDocument']}"
                    ),
                )
            )
        return sorted(out, key=lambda f: f.filed, reverse=True)
