import json
from datetime import date
from decimal import Decimal

import pytest

from filingcheck.application.check_numeric import NeiReason, NumericVerifier
from filingcheck.domain.errors import LLMOutputInvalidError
from filingcheck.domain.models import (
    Claim,
    ClaimType,
    Company,
    Fact,
    FiscalPeriod,
    Label,
    Metric,
    Period,
    Prediction,
)
from tests.fakes import InMemoryFactRepository, QueuedLLM

BOEING = Company(cik="12927", ticker="BA", name="BOEING CO")
APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")


class _Resolver:
    def __init__(self, *companies: Company) -> None:
        self._by = {}
        for c in companies:
            self._by[c.ticker.lower()] = c  # type: ignore[union-attr]
            self._by[c.name.lower()] = c

    def resolve(self, query: str) -> Company | None:
        return self._by.get(query.strip().lower())


def _fact(
    co: Company,
    metric: Metric,
    fy: int,
    fp: str,
    value: str,
    *,
    end: date | None = None,
    filed: date = date(2024, 8, 1),
    unit: str = "USD",
) -> Fact:
    return Fact(
        cik=co.cik,
        metric=metric,
        period=Period(fiscal_year=fy, fiscal_period=FiscalPeriod(fp), end=end or date(fy, 6, 30)),
        value=Decimal(value),
        unit=unit,
        form="10-Q" if fp != "FY" else "10-K",
        accession=f"acc-{fy}{fp}",
        filed=filed,
        source_concept="Concept",
    )


def _repo(*facts: Fact) -> InMemoryFactRepository:
    repo = InMemoryFactRepository()
    repo.upsert(facts)
    return repo


CASH_24 = _fact(BOEING, Metric.CASH, 2024, "Q2", "10894000000")
CASH_23 = _fact(BOEING, Metric.CASH, 2023, "Q2", "12000000000", filed=date(2023, 8, 1))


def _x(**fields: object) -> str:
    base: dict[str, object] = {
        "company": "BOEING CO",
        "ticker": "BA",
        "metric": "cash",
        "kind": "value",
        "fiscal_year": 2024,
        "fiscal_period": "Q2",
        "amount_text": "$10.9 billion",
        "direction": None,
    }
    return json.dumps({**base, **fields})


def _check(
    text: str,
    extraction: str | Exception,
    *facts: Fact,
    as_of: date | None = date(2026, 11, 3),
    companies: tuple[Company, ...] = (BOEING,),
) -> tuple[Prediction, QueuedLLM]:
    llm = QueuedLLM([extraction])
    repo = _repo(*(facts or (CASH_24, CASH_23)))
    verifier = NumericVerifier(llm, _Resolver(*companies), repo, as_of=as_of)
    claim = Claim(id="c1", text=text, claim_type=ClaimType.NUMERIC)
    return verifier.verify(claim), llm


CASH_TEXT = "BOEING CO reported cash and cash equivalents of $10.9 billion in Q2 fiscal 2024."


def test_supported_value_claim_cites_the_xbrl_fact() -> None:
    p, llm = _check(CASH_TEXT, _x())
    assert p.label is Label.SUPPORTED and p.confidence == 1.0
    (cite,) = p.citations
    assert (cite.accession, cite.value, cite.period) == (
        "acc-2024Q2",
        CASH_24.value,
        CASH_24.period,
    )
    assert (p.input_tokens, p.output_tokens) == (7, 3)
    # the claim is data in the user turn, never in the system prompt
    assert llm.calls[0][0].role == "system" and CASH_TEXT not in llm.calls[0][0].content
    assert CASH_TEXT in llm.calls[0][1].content


@pytest.mark.parametrize("amount", ["$10.7 billion", "$10.9 million", "$16.3 billion"])
def test_wrong_amount_is_refuted_with_citation(amount: str) -> None:
    p, _ = _check(CASH_TEXT.replace("$10.9 billion", amount), _x(amount_text=amount))
    assert p.label is Label.REFUTED and p.citations


def test_news_style_short_name_resolves_through_ticker() -> None:
    text = "Boeing ended Q2 fiscal 2024 holding $10.9bn in cash and cash equivalents."
    p, _ = _check(text, _x(company="Boeing", amount_text="$10.9bn"))
    assert p.label is Label.SUPPORTED


def test_loss_wording_makes_the_amount_negative() -> None:
    ni = _fact(BOEING, Metric.NET_INCOME, 2024, "Q2", "-1200000000")
    text = "BOEING CO reported a net loss of $1.2 billion in Q2 fiscal 2024."
    x = _x(metric="net_income", amount_text="$1.2 billion")
    assert _check(text, x, ni)[0].label is Label.SUPPORTED
    profit = ni.model_copy(update={"value": Decimal("1200000000")})
    assert _check(text, x, profit)[0].label is Label.REFUTED


def test_eps_needs_the_basis_written_in_the_text() -> None:
    eps = _fact(BOEING, Metric.EPS_DILUTED, 2024, "Q2", "-0.67", unit="USD/shares")
    ok = "BOEING CO reported diluted earnings of -$0.67 per share in Q2 fiscal 2024."
    x = _x(metric="eps_diluted", amount_text="-$0.67")
    assert _check(ok, x, eps)[0].label is Label.SUPPORTED
    p, _ = _check("Boeing posted EPS of -$0.67 in Q2 fiscal 2024.", x, eps)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, NeiReason.EPS_BASIS_UNSTATED)


def test_ambiguous_precision_abstains() -> None:
    text = "Boeing held $10,900 million in cash in Q2 fiscal 2024."
    p, _ = _check(text, _x(amount_text="$10,900 million"))
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, NeiReason.AMBIGUOUS_PRECISION)


def test_direction_claims() -> None:
    down = (
        "BOEING CO's cash and cash equivalents decreased in Q2 fiscal 2024 "
        "compared with Q2 fiscal 2023."
    )
    x = _x(kind="direction", amount_text=None, direction="down")
    p, _ = _check(down, x)
    assert p.label is Label.SUPPORTED and len(p.citations) == 2
    up = down.replace("decreased", "increased")
    assert (
        _check(up, _x(kind="direction", amount_text=None, direction="up"))[0].label is Label.REFUTED
    )
    flat = _fact(BOEING, Metric.CASH, 2023, "Q2", CASH_24.value.to_eng_string())
    p, _ = _check(down, x, CASH_24, flat)
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, NeiReason.NO_CHANGE)


@pytest.mark.parametrize(
    ("text", "extraction", "reason"),
    [
        # nothing filed for that period (yet)
        (CASH_TEXT.replace("2024", "2027"), _x(fiscal_year=2027), NeiReason.NO_FACT),
        # the LLM's number must be in the text
        (CASH_TEXT, _x(amount_text="$10.8 billion"), NeiReason.EXTRACTION_REJECTED),
        # ... and so must its year and quarter
        (CASH_TEXT, _x(fiscal_year=2023), NeiReason.EXTRACTION_REJECTED),
        (CASH_TEXT, _x(fiscal_period="Q3"), NeiReason.EXTRACTION_REJECTED),
        # ... and its direction
        (
            "Boeing's cash decreased in Q2 fiscal 2024 from a year earlier.",
            _x(kind="direction", amount_text=None, direction="up"),
            NeiReason.EXTRACTION_REJECTED,
        ),
        (
            "BOEING CO posted a diluted loss of -$0.67 per share in Q2 fiscal 2024.",
            _x(metric="eps_diluted", amount_text="-$0.67"),
            NeiReason.UNSUPPORTED_CLAIM,
        ),
        (CASH_TEXT, _x(metric=None), NeiReason.METRIC_UNKNOWN),
        (CASH_TEXT, _x(kind=None), NeiReason.UNSUPPORTED_CLAIM),
        (CASH_TEXT, _x(fiscal_period=None), NeiReason.PERIOD_UNSTATED),
        (
            "Boeing's cash of $10.9 billion in Q2 fiscal 2024 was up 5%.",
            _x(),
            NeiReason.UNSUPPORTED_CLAIM,
        ),
        (
            "Boeing had $10.9 billion in cash in Q2 fiscal 2024, up from $9.1 billion.",
            _x(),
            NeiReason.UNSUPPORTED_CLAIM,
        ),
        (
            "Boeing did not have $10.9 billion in cash in Q2 fiscal 2024.",
            _x(),
            NeiReason.UNSUPPORTED_CLAIM,
        ),
        (
            "Boeing had $10.9 billion in cash in calendar Q2 2024.",
            _x(),
            NeiReason.CALENDAR_PERIOD,
        ),
        # ticker the text doesn't support: never trust an LLM guess of the company
        (
            "Airbus had $10.9 billion in cash in Q2 fiscal 2024.",
            _x(company="Airbus"),
            NeiReason.COMPANY_UNRESOLVED,
        ),
        (CASH_TEXT, _x(ticker="ZZZZ", company="Zed"), NeiReason.COMPANY_UNRESOLVED),
    ],
)
def test_abstains(text: str, extraction: str, reason: NeiReason) -> None:
    p, _ = _check(text, extraction)
    assert (p.label, p.rationale, p.citations) == (Label.NOT_ENOUGH_INFO, reason, ())
    assert p.confidence == 0.0


def test_facts_filed_after_as_of_are_invisible() -> None:
    late = CASH_24.model_copy(update={"filed": date(2026, 12, 1)})
    p, _ = _check(CASH_TEXT, _x(), late, CASH_23)
    assert p.rationale == NeiReason.NO_FACT
    assert _check(CASH_TEXT, _x(), late, CASH_23, as_of=None)[0].label is Label.SUPPORTED


def test_year_without_fiscal_or_calendar_needs_a_december_year_end() -> None:
    dec = _fact(BOEING, Metric.REVENUE, 2024, "FY", "66500000000", end=date(2024, 12, 31))
    text = "Boeing posted revenue of $66.5 billion in 2024."
    x = _x(metric="revenue", fiscal_period="FY", amount_text="$66.5 billion")
    assert _check(text, x, dec)[0].label is Label.SUPPORTED

    sep = _fact(APPLE, Metric.REVENUE, 2024, "FY", "391000000000", end=date(2024, 9, 28))
    text = "Apple posted revenue of $391.0 billion in 2024."
    x = _x(
        company="Apple",
        ticker="AAPL",
        metric="revenue",
        fiscal_period="FY",
        amount_text="$391.0 billion",
    )
    p, _ = _check(text, x, sep, companies=(APPLE,))
    assert p.rationale == NeiReason.PERIOD_AMBIGUOUS


def test_invalid_llm_output_abstains_and_records_the_error() -> None:
    p, _ = _check(CASH_TEXT, LLMOutputInvalidError("bad json"))
    assert p.label is Label.NOT_ENOUGH_INFO and p.error == "LLMOutputInvalidError"


def test_amount_and_sign_come_from_the_text_not_the_llm_copy() -> None:
    op = _fact(BOEING, Metric.OPERATING_INCOME, 2024, "Q2", "-9200000000")
    text = "BOEING CO reported an operating loss of $9.2 billion in Q2 fiscal 2024."
    # the LLM adds a minus for the loss: still the same amount
    x = _x(metric="operating_income", amount_text="-$9.2 billion")
    assert _check(text, x, op)[0].label is Label.SUPPORTED

    # the LLM drops a written minus: the text's sign wins, so a sign error stays Refuted
    eps = _fact(BOEING, Metric.EPS_DILUTED, 2024, "Q2", "0.67", unit="USD/shares")
    text = "BOEING CO reported diluted earnings of -$0.67 per share in Q2 fiscal 2024."
    x = _x(metric="eps_diluted", amount_text="$0.67")
    assert _check(text, x, eps)[0].label is Label.REFUTED

    # digits the text doesn't contain are still rejected
    p, _ = _check(CASH_TEXT, _x(amount_text="-$10.8 billion"))
    assert p.rationale == NeiReason.EXTRACTION_REJECTED


# Scope guard (19 Nov): the XBRL concept is company-level and the path checks only the
# number/direction/period, so a sub-company scope or a stated cause must not be decided here.
MERCK_ROW = (  # gold-b3831531a4-r: was Supported against total company revenue
    "Merck & Co., Inc. reported that combined worldwide sales of Januvia and Janumet increased "
    "in the second quarter of fiscal 2023, driven mainly by stronger U.S. demand and pricing."
)
WALMART_ROW = (  # gold-709682e73d-r: direction true, cause false, was Supported
    "Walmart Inc. said its operating cash flow rose in fiscal 2023 versus fiscal 2022 mainly "
    "because operating income grew and it bought more inventory."
)
_DIRECTION_UP = _x(kind="direction", amount_text=None, direction="up")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (MERCK_ROW, NeiReason.SUB_COMPANY_SCOPE),
        (WALMART_ROW, NeiReason.CAUSAL_CLAUSE),
        # causal variants
        ("Boeing's cash increased in Q2 fiscal 2024 due to debt issuance.", "causal"),
        ("Boeing's cash increased in Q2 fiscal 2024, driven by debt issuance.", "causal"),
        ("Boeing's cash increased in Q2 fiscal 2024 as a result of new debt.", "causal"),
        ("Boeing's cash rise in Q2 fiscal 2024 was attributable to new debt.", "causal"),
        ("Boeing's cash increased in Q2 fiscal 2024 because it issued debt.", "causal"),
        ("Boeing's cash increased in Q2 fiscal 2024, primarily reflecting new debt.", "causal"),
        # scope variants
        ("Boeing's Commercial Airplanes segment revenue increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's Defense division revenue increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's U.S. revenue increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's revenue in Europe increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's international sales increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's revenue from services increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's product line revenue increased in Q2 fiscal 2024.", "scope"),
        ("Boeing's Asia Pacific revenue increased in Q2 fiscal 2024.", "scope"),
    ],
)
def test_scope_guard_abstains_before_extraction(text: str, reason: str) -> None:
    p, llm = _check(text, _DIRECTION_UP)
    want = {"causal": NeiReason.CAUSAL_CLAUSE, "scope": NeiReason.SUB_COMPANY_SCOPE}
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, want.get(reason, reason))
    assert llm.calls == []  # deterministic: no LLM call spent


@pytest.mark.parametrize(
    "text",
    [
        "BOEING CO's cash and cash equivalents increased in Q2 fiscal 2024 compared with Q2 "
        "fiscal 2023.",
        "Boeing's cash and cash equivalents climbed in Q2 fiscal 2024 from a year earlier, "
        "underscoring the scale of the franchise.",
        "Boeing's cash and cash equivalents rose in Q2 fiscal 2024, a figure we view as a useful "
        "baseline for the planemaker's product and technology roadmap.",
    ],
)
def test_plain_company_level_claims_are_still_decided(text: str) -> None:
    p, _ = _check(text, _DIRECTION_UP)
    assert p.label is Label.REFUTED and p.citations  # cash fell 12.0B -> 10.9B


_NUMERIC_SETS = [
    "data/testsets/gold/gold_candidates_seed2026_pc2_asof2026-11-03.jsonl",
    "data/testsets/paraphrase/seed42_limit2_asof2026-11-03_para_sonnet.jsonl",
    "data/testsets/seed42_limit2_asof2026-11-03.jsonl",
    "data/testsets/seed42_limit10_asof2026-11-03.jsonl",
]


@pytest.mark.parametrize("path", _NUMERIC_SETS)
def test_scope_guard_never_fires_on_the_numeric_rows_of_our_test_sets(path: str) -> None:
    """Read-only over local test sets (data/ is not committed, so skip when absent)."""
    from pathlib import Path

    file = Path(__file__).resolve().parents[3] / path
    if not file.exists():
        pytest.skip(f"{path} not present")
    rows = [json.loads(line)["claim"] for line in file.read_text().splitlines() if line]
    numeric = [r["text"] for r in rows if r["claim_type"] == "numeric"]
    assert numeric
    guarded = {NeiReason.CAUSAL_CLAUSE, NeiReason.SUB_COMPANY_SCOPE}
    fired = []
    for text in numeric:
        p, _ = _check(text, LLMOutputInvalidError("stop after the screens"))
        if p.rationale in guarded:
            fired.append(text)
    assert fired == []


def test_brand_qualified_metric_abstains_after_company_is_known() -> None:
    # 20 Nov: no scope word, so the text screens pass; once the company is resolved, "Services"
    # in front of "revenue" is not the company's own name, so it is not a company-level concept.
    sep = _fact(APPLE, Metric.REVENUE, 2024, "FY", "96169000000", end=date(2024, 9, 28))
    text = "Apple's Services revenue was $96.2 billion in fiscal 2024."
    x = _x(
        company="Apple",
        ticker="AAPL",
        metric="revenue",
        fiscal_year=2024,
        fiscal_period="FY",
        amount_text="$96.2 billion",
    )
    p, llm = _check(text, x, sep, companies=(APPLE,))
    assert (p.label, p.rationale) == (Label.NOT_ENOUGH_INFO, NeiReason.SUB_COMPANY_SCOPE)
    assert len(llm.calls) == 1 and p.input_tokens == 7  # extraction tokens still counted
