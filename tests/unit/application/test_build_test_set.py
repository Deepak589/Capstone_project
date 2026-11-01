from datetime import date
from decimal import Decimal

from filingcheck.application.build_test_set import build_test_set
from filingcheck.domain.models import (
    Company,
    Fact,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Metric,
    Period,
)

APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")


def _fact(year: int, value: str, metric: Metric = Metric.REVENUE, unit: str = "USD") -> Fact:
    return Fact(
        cik=APPLE.cik,
        metric=metric,
        period=Period(
            fiscal_year=year,
            fiscal_period=FiscalPeriod.FY,
            start=date(year - 1, 10, 1),
            end=date(year, 9, 30),
        ),
        value=Decimal(value),
        unit=unit,
        form="10-K",
        accession=f"0000320193-{year % 100}-000001",
        filed=date(year, 11, 1),
        source_concept="Revenues",
    )


FACTS = [_fact(2022, "394328000000"), _fact(2023, "383285000000"), _fact(2024, "391035000000")]


def _build(seed: int = 7, facts: list[Fact] | None = None) -> list[LabelledClaim]:
    return build_test_set({APPLE: facts or FACTS}, seed=seed, per_company=3)


def _by_kind(claims: list[LabelledClaim], kind: str | None) -> list[LabelledClaim]:
    return [c for c in claims if c.perturbation == kind]


def test_same_seed_gives_identical_output_and_other_seed_differs() -> None:
    assert _build(7) == _build(7)
    assert _build(7) != _build(8)


def test_input_order_does_not_change_output() -> None:
    assert _build(7, list(reversed(FACTS))) == _build(7)


def test_supported_claim_states_true_value_and_cites_the_fact() -> None:
    claim = next(c for c in _build() if c.claim.id == "AAPL-revenue-2023FY-sup")
    assert claim.label is Label.SUPPORTED
    assert "$383.3 billion" in claim.claim.text
    assert "fiscal 2023" in claim.claim.text
    assert claim.claim.asserted_value == Decimal("383285000000")
    (cite,) = claim.evidence
    assert cite.accession == "0000320193-23-000001"
    assert cite.value == Decimal("383285000000")


def test_number_perturbation_is_refuted_and_text_differs_from_truth() -> None:
    claims = _by_kind(_build(), "number")
    assert claims
    for c in claims:
        truth = next(f for f in FACTS if f.period == c.claim.period)
        assert c.label is Label.REFUTED
        assert c.claim.asserted_value != truth.value
        assert c.evidence[0].value == truth.value


def test_period_perturbation_uses_another_periods_value_under_this_period() -> None:
    claims = _by_kind(_build(), "period")
    assert claims
    for c in claims:
        truth = next(f for f in FACTS if f.period == c.claim.period)
        assert c.label is Label.REFUTED
        assert c.claim.asserted_value != truth.value
        assert c.claim.asserted_value in {f.value for f in FACTS}


def test_direction_claims_match_the_data() -> None:
    claims = [c for c in _build() if "-dir-" in c.claim.id]
    assert {c.label for c in claims} == {Label.SUPPORTED, Label.REFUTED}
    for c in claims:
        # 2023 fell vs 2022; 2024 rose vs 2023
        year = c.claim.period.fiscal_year  # type: ignore[union-attr]
        says_up = "increased" in c.claim.text
        really_up = year == 2024
        assert (c.label is Label.SUPPORTED) == (says_up == really_up)
        assert len(c.evidence) == 2


def test_not_enough_info_claim_is_for_a_period_with_no_fact() -> None:
    claims = [c for c in _build() if c.label is Label.NOT_ENOUGH_INFO]
    assert len(claims) == 1
    (c,) = claims
    assert c.claim.period.fiscal_year == 2025  # type: ignore[union-attr]
    assert c.evidence == ()
    assert c.perturbation == "unreported_period"


def test_ids_are_unique_and_every_label_is_present() -> None:
    claims = _build()
    assert len({c.claim.id for c in claims}) == len(claims)
    assert {c.label for c in claims} == set(Label)


def test_eps_is_rendered_per_share() -> None:
    eps = [_fact(2023, "6.13", Metric.EPS_DILUTED, "USD/shares")]
    claims = _build(facts=eps)
    sup = next(c for c in claims if c.label is Label.SUPPORTED)
    assert "$6.13 per share" in sup.claim.text


def test_single_fact_company_gets_no_period_or_direction_claims() -> None:
    claims = _build(facts=[_fact(2024, "391035000000")])
    assert {c.perturbation for c in claims} <= {None, "number", "unreported_period"}


def test_only_the_last_three_fiscal_years_get_claims_but_older_facts_still_serve_direction() -> (
    None
):
    facts = [_fact(y, str(100 + y * 10)) for y in range(2019, 2025)]
    claims = build_test_set({APPLE: facts}, seed=1, per_company=50)
    years = {c.claim.period.fiscal_year for c in claims if c.claim.period}  # type: ignore[union-attr]
    assert years == {2022, 2023, 2024, 2025}  # 2025 is the Not Enough Info claim
    # 2022 direction claim compares against 2021, which sits outside the window
    assert any(c.claim.id.endswith("2022FY-dir-sup") for c in claims)


def test_partial_current_year_does_not_push_a_full_year_out_of_the_window() -> None:
    q1 = _fact(2025, "500").model_copy(
        update={
            "period": Period(
                fiscal_year=2025, fiscal_period=FiscalPeriod.Q1, end=date(2024, 12, 31)
            )
        }
    )
    facts = [_fact(y, str(100 + y)) for y in (2022, 2023, 2024)] + [q1]
    claims = build_test_set({APPLE: facts}, seed=1, per_company=50)
    assert any(c.claim.period.fiscal_year == 2022 for c in claims)  # type: ignore[union-attr]
