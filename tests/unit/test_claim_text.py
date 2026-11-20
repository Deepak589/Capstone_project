import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL
from filingcheck.domain.claim_text import (
    CAUSAL,
    SUB_SCOPE,
    Amount,
    Match,
    compare,
    parse_amount,
    quarters_in,
    scoped_metric,
)
from filingcheck.domain.models import Company, Metric


@pytest.mark.parametrize(
    ("text", "value", "precision"),
    [
        ("$10.9bn", "10.9e9", "0.1e9"),
        ("$10.9 billion", "10.9e9", "0.1e9"),
        ("$94.9B", "94.9e9", "0.1e9"),
        ("$716.0 million", "716.0e6", "0.1e6"),
        ("$9.2m", "9.2e6", "0.1e6"),
        ("-$0.67", "-0.67", "0.01"),
        ("$1.64 per share", "1.64", "0.01"),
        ("$13 billion", "13e9", "1e9"),
    ],
)
def test_parse_amount_reads_value_and_precision(text: str, value: str, precision: str) -> None:
    a = parse_amount(text)
    assert a is not None
    assert a.value == Decimal(value) and a.precision == Decimal(precision)


def test_trailing_zeros_widen_only_the_coarse_precision() -> None:
    a = parse_amount("$10,900 million")
    assert a == Amount(value=Decimal("10900e6"), precision=Decimal("1e6"), coarse=Decimal("100e6"))


@pytest.mark.parametrize("text", ["", "revenue rose", "10.9 billion", "$", "6%"])
def test_parse_amount_none_without_a_dollar_amount(text: str) -> None:
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    ("claimed", "actual", "expected"),
    [
        ("$10.9 billion", "10894000000", Match.MATCH),  # actual rounds to the stated figure
        ("$10.9 billion", "10950000000", Match.MATCH),  # boundary is inclusive
        ("$10.9 billion", "10950000001", Match.MISMATCH),
        ("$10.7 billion", "10894000000", Match.MISMATCH),  # 2% hard negative
        ("$10.9 million", "10894000000", Match.MISMATCH),  # scale slip
        ("-$0.67", "-0.67", Match.MATCH),
        ("-$0.67", "0.67", Match.MISMATCH),  # sign must agree
        ("$10,900 million", "10894000000", Match.AMBIGUOUS),  # only right at coarse precision
        ("$10,900 million", "12000000000", Match.MISMATCH),
    ],
)
def test_compare(claimed: str, actual: str, expected: Match) -> None:
    a = parse_amount(claimed)
    assert a is not None
    assert compare(a, Decimal(actual)) is expected


@pytest.mark.parametrize(
    ("text", "quarters"),
    [
        ("in Q2 fiscal 2024", {"Q2"}),
        ("in the second quarter of fiscal 2024", {"Q2"}),
        ("fourth-quarter revenue", {"Q4"}),
        ("in fiscal 2024", set()),
        ("Q1 fiscal 2024 compared with Q1 fiscal 2023", {"Q1"}),
    ],
)
def test_quarters_in(text: str, quarters: set[str]) -> None:
    assert quarters_in(text) == quarters


# Scope guard, second pass (20 Nov). Claims from an independent probe of the 19 Nov regexes.
AAPL = Company(cik="320193", ticker="AAPL", name="Apple Inc.")
AMZN = Company(cik="1018724", ticker="AMZN", name="AMAZON COM INC")
GOOGL = Company(cik="1652044", ticker="GOOGL", name="Alphabet Inc.")
NVDA = Company(cik="1045810", ticker="NVDA", name="NVIDIA CORP")
META = Company(cik="1326801", ticker="META", name="Meta Platforms, Inc.")
TSLA = Company(cik="1318605", ticker="TSLA", name="Tesla, Inc.")
MSFT = Company(cik="789019", ticker="MSFT", name="MICROSOFT CORP")
COST = Company(cik="909832", ticker="COST", name="COSTCO WHOLESALE CORP /NEW")
X = Company(cik="1163302", ticker="X", name="UNITED STATES STEEL CORP")
IBM = Company(cik="51143", ticker="IBM", name="INTERNATIONAL BUSINESS MACHINES CORP")
HON = Company(cik="773840", ticker="HON", name="HONEYWELL INTERNATIONAL INC")
JCI = Company(cik="833444", ticker="JCI", name="Johnson Controls International plc")
ETN = Company(cik="1551182", ticker="ETN", name="Eaton Corp plc")
V = Company(cik="1403161", ticker="V", name="VISA INC.")
PFE = Company(cik="78003", ticker="PFE", name="PFIZER INC")
PG = Company(cik="80424", ticker="PG", name="PROCTER & GAMBLE Co")
MCD = Company(cik="63908", ticker="MCD", name="MCDONALDS CORP")
BA = Company(cik="12927", ticker="BA", name="BOEING CO")
VZ = Company(cik="732712", ticker="VZ", name="VERIZON COMMUNICATIONS INC")

# Company-level claims the probe expects to pass every text screen (SUB_SCOPE, CAUSAL).
PROBE_PLAIN = [
    "Honeywell International reported 2024 revenue of $38.5 billion.",
    "Johnson Controls International had net income of $1.7 billion in fiscal 2024.",
    "Eaton's operating income was $4.0 billion in 2023.",
    "Revenue rose to $391 billion in fiscal 2024.",
    "Net income was $97 billion, up from $57 billion.",
    "Total revenue of $60.9 billion in Q4 2024 exceeded Q3.",
    "Capital expenditures offset by asset sales totaled $2 billion in 2023.",
    "Operating cash flow was $110 billion for fiscal 2024.",
    "Gross margin was 46.2% for fiscal 2024.",
    "Amazon's net sales were $575 billion in 2023.",
    "Cash and cash equivalents were $29.9 billion at year end.",
    "Total assets were $364 billion at September 28, 2024.",
    "Microsoft's revenue increased 16% to $245 billion in fiscal 2024.",
    "UnitedStates Steel reported net earnings of $0.9 billion.",
    "Visa's net revenue was $35.9 billion in fiscal 2024.",
    "Operating income decreased to $3.2 billion in Q2 2024.",
    "Costco's membership fee revenue was $4.8 billion.",
    "International Business Machines reported revenue of $62.8 billion in 2023.",
    "Total net sales of $383 billion were reported for fiscal 2023.",
    "Pfizer's diluted EPS was $1.58 in 2024.",
    "R&D expense was $31.4 billion in 2024, according to the filing.",
    "Procter & Gamble net sales were $84 billion; us investors saw growth.",
    "Long-term debt totaled $85.8 billion in fiscal 2024.",
    "Meta's free cash flow was $52 billion, largely in line with guidance.",
]


@pytest.mark.parametrize("text", PROBE_PLAIN)
def test_text_screens_pass_plain_claims(text: str) -> None:
    # "offset" without a cause, "largely in line", and a company named "International
    # Business" used to trip these.
    assert SUB_SCOPE.search(text) is None and CAUSAL.search(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Margin expanded on lower input costs to 45%.",
        "Revenue grew as higher volumes lifted sales to $10 billion.",
        "Costs rose given higher wages to $5 billion.",
        "Net income rose following the sale of the unit.",
        "Revenue rose to $5 billion, partly offset by weaker demand.",
        "Operating income rose, largely because of pricing.",
    ],
)
def test_causal_catches_on_as_given_following(text: str) -> None:
    assert CAUSAL.search(text)


@pytest.mark.parametrize(
    ("text", "metric", "company"),
    [
        ("iPhone sales fell to $201 billion in fiscal 2024.", Metric.REVENUE, AAPL),
        ("Services revenue was $96 billion in fiscal 2024.", Metric.REVENUE, AAPL),
        ("Apple Mac revenue fell to $30 billion.", Metric.REVENUE, AAPL),
        ("Azure revenue grew 30% in fiscal 2024.", Metric.REVENUE, MSFT),
        ("Cloud revenue rose to $12 billion after the acquisition.", Metric.REVENUE, MSFT),
        ("Microsoft generated $26 billion in cloud revenue.", Metric.REVENUE, MSFT),
        ("AWS operating income was $24.6 billion in 2023.", Metric.OPERATING_INCOME, AMZN),
        (
            "Amazon reported advertising revenue of $47 billion in fiscal 2023.",
            Metric.REVENUE,
            AMZN,
        ),
        ("Google Cloud revenue was $33 billion in 2023.", Metric.REVENUE, GOOGL),
        ("Data center revenue hit $47.5 billion in fiscal 2024.", Metric.REVENUE, NVDA),
        ("Gaming revenue was $2.9 billion in Q1.", Metric.REVENUE, NVDA),
        ("Advertising revenue was $131 billion in 2023.", Metric.REVENUE, META),
        ("Tesla's automotive revenue was $82 billion in 2023.", Metric.REVENUE, TSLA),
        ("Tesla said its energy revenue rose in fiscal 2024.", Metric.REVENUE, TSLA),
        # probe "plain" rows that are not company-level after all (deliberate catches):
        ("Costco's membership fee revenue was $4.8 billion.", Metric.REVENUE, COST),
        ("Meta's free cash flow was $52 billion.", Metric.OPERATING_CASH_FLOW, META),
        ("UnitedStates Steel reported net earnings of $0.9 billion.", Metric.NET_INCOME, X),
        # digits, symbols and abbreviations right before the metric are qualifiers too
        ("Tesla's Model 3 revenue rose in fiscal 2024.", Metric.REVENUE, TSLA),
        ("Microsoft 365 revenue rose in Q2 fiscal 2024.", Metric.REVENUE, MSFT),
        ("Apple's iPhone 15 sales were $200 billion in fiscal 2024.", Metric.REVENUE, AAPL),
        ("Boeing's 737 revenue increased in Q2 fiscal 2024.", Metric.REVENUE, BA),
        ("Alphabet's Google Cloud (GCP) revenue rose in Q2 fiscal 2024.", Metric.REVENUE, GOOGL),
        ("Apple's U.K. revenue was $30 billion in fiscal 2024.", Metric.REVENUE, AAPL),
        # no wording for the extracted metric at all: fail closed
        ("Apple's top three products made $300 billion in fiscal 2024.", Metric.REVENUE, AAPL),
    ],
)
def test_scoped_metric_catches_brand_and_business_qualifiers(
    text: str, metric: Metric, company: Company
) -> None:
    assert scoped_metric(text, metric, company)


@pytest.mark.parametrize(
    ("text", "metric", "company"),
    [
        ("Honeywell International reported 2024 revenue of $38.5 billion.", Metric.REVENUE, HON),
        (
            "Johnson Controls International had net income of $1.7 billion in fiscal 2024.",
            Metric.NET_INCOME,
            JCI,
        ),
        ("Eaton's operating income was $4.0 billion in 2023.", Metric.OPERATING_INCOME, ETN),
        ("Revenue rose to $391 billion in fiscal 2024.", Metric.REVENUE, AAPL),
        ("Net income was $97 billion, up from $57 billion.", Metric.NET_INCOME, AAPL),
        ("Total revenue of $60.9 billion in Q4 2024 exceeded Q3.", Metric.REVENUE, AAPL),
        ("Operating cash flow was $110 billion for fiscal 2024.", Metric.OPERATING_CASH_FLOW, AAPL),
        ("Amazon's net sales were $575 billion in 2023.", Metric.REVENUE, AMZN),
        ("Cash and cash equivalents were $29.9 billion at year end.", Metric.CASH, AAPL),
        ("Total assets were $364 billion at September 28, 2024.", Metric.TOTAL_ASSETS, AAPL),
        ("Microsoft's revenue increased 16% to $245 billion in fiscal 2024.", Metric.REVENUE, MSFT),
        ("Visa's net revenue was $35.9 billion in fiscal 2024.", Metric.REVENUE, V),
        ("Operating income decreased to $3.2 billion in Q2 2024.", Metric.OPERATING_INCOME, AAPL),
        (
            "International Business Machines reported revenue of $62.8 billion in 2023.",
            Metric.REVENUE,
            IBM,
        ),
        ("Total net sales of $383 billion were reported for fiscal 2023.", Metric.REVENUE, AAPL),
        ("Pfizer's diluted EPS was $1.58 in 2024.", Metric.EPS_DILUTED, PFE),
        (
            "R&D expense was $31.4 billion in 2024, according to the filing.",
            Metric.RND_EXPENSE,
            AAPL,
        ),
        (
            "Procter & Gamble net sales were $84 billion; us investors saw growth.",
            Metric.REVENUE,
            PG,
        ),
        ("McDonald's posted operating income of $3.3 billion.", Metric.OPERATING_INCOME, MCD),
        ("Apple Inc.'s cash and cash equivalents rose in Q2 fiscal 2024.", Metric.CASH, AAPL),
        (
            "Verizon's (VZ) diluted earnings per share rose in Q2 fiscal 2026.",
            Metric.EPS_DILUTED,
            VZ,
        ),
        (
            "COSTCO WHOLESALE CORP /NEW's total assets rose in fiscal 2025.",
            Metric.TOTAL_ASSETS,
            COST,
        ),
        ("Boeing ended Q2 fiscal 2024 holding $10.9bn in cash.", Metric.CASH, BA),
        ("$VZ diluted EPS fell in Q2 fiscal 2026 from a year earlier.", Metric.EPS_DILUTED, VZ),
        (
            "PFIZER INC reported diluted earnings per share of $-0.04 per share.",
            Metric.EPS_DILUTED,
            PFE,
        ),
        (
            "SLB posted net income of $739.0M in Q3 fiscal 2024, a result we view as the anchor "
            "for our near-term earnings model.",  # commentary after the clause is not scope
            Metric.NET_INCOME,
            Company(cik="87347", ticker="SLB", name="SLB LIMITED/NV"),
        ),
    ],
)
def test_scoped_metric_passes_company_level_wording(
    text: str, metric: Metric, company: Company
) -> None:
    assert not scoped_metric(text, metric, company)


_ROOT = Path(__file__).resolve().parents[2]
# Known, accepted abstention: "the Magic Kingdom's top line" (a park, not the company).
_EXPECTED_SCOPED = {"DIS-revenue-2024Q2-dir-sup"}


def test_scoped_metric_on_every_numeric_row_of_our_test_sets() -> None:
    """Read-only over local data (not committed): gold metric + SEC company name per row."""
    tickers = (
        _ROOT
        / "data/cache/sec"
        / f"{hashlib.sha256(COMPANY_TICKERS_URL.encode()).hexdigest()}.json"
    )
    files = sorted((_ROOT / "data/testsets").rglob("*.jsonl"))
    if not tickers.exists() or not files:
        pytest.skip("local SEC cache / test sets not present")
    names = {e["ticker"]: e for e in json.loads(tickers.read_text())["data"].values()}
    fired, n = set(), 0
    for f in files:
        for line in f.read_text().splitlines():
            c = json.loads(line)["claim"] if line else None
            if c is None or c["claim_type"] != "numeric":
                continue
            e = names[c["company"].replace(".", "-")]
            co = Company(cik=e["cik_str"], ticker=e["ticker"], name=e["title"])
            n += 1
            if scoped_metric(c["text"], Metric(c["metric"]), co):
                fired.add(c["id"])
    assert n > 10_000
    assert fired == _EXPECTED_SCOPED
