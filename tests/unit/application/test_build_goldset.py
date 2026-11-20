import json
from datetime import date

import pytest

from filingcheck.application.build_goldset import GOLD_SYSTEM, check_generated, make_gold_claims
from filingcheck.domain.errors import LLMOutputInvalidError
from filingcheck.domain.models import CitationKind, ClaimType, Company, FiscalPeriod, Label
from filingcheck.domain.retrieval import Chunk, ChunkMetadata, Section
from tests.fakes import QueuedLLM

APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")
TEXT = (
    "The Company depends on component and product manufacturing provided by outsourcing "
    "partners, many of which are located outside of the U.S. Substantially all of the "
    "Company's hardware products are manufactured by outsourcing partners primarily in Asia."
)
QUOTE = (
    "Substantially all of the Company's hardware products are manufactured by outsourcing "
    "partners primarily in Asia."
)


def _chunk(fp: FiscalPeriod = FiscalPeriod.FY, text: str = TEXT) -> Chunk:
    meta = ChunkMetadata(
        cik=APPLE.cik,
        ticker="AAPL",
        form="10-K" if fp is FiscalPeriod.FY else "10-Q",
        accession="0000320193-25-000079",
        filed=date(2025, 10, 31),
        fiscal_year=2025,
        fiscal_period=fp,
        period_end=date(2025, 9, 27),
        section=Section.RISK_FACTORS,
        section_title="Item 1A. Risk Factors",
        chunk_index=12,
    )
    return Chunk(id="0000320193-25-000079:section-v1:12", text=text, metadata=meta)


def _gen(**kw: object) -> str:
    base = {
        "skip": False,
        "supported": "Apple said in fiscal 2025 that outsourcing partners in Asia make most of "
        "its hardware.",
        "refuted": "Apple said in fiscal 2025 that it makes most of its hardware in its own "
        "U.S. factories.",
        "quote": QUOTE,
    }
    return json.dumps(base | kw)


def test_one_passage_makes_a_supported_and_a_refuted_claim_with_evidence() -> None:
    llm = QueuedLLM([_gen()])
    kept, rejected = make_gold_claims([(_chunk(), APPLE)], llm)
    assert rejected == []
    sup, ref = kept
    assert (sup.label, ref.label) == (Label.SUPPORTED, Label.REFUTED)
    assert (sup.perturbation, ref.perturbation) == (None, "contradiction")
    assert sup.claim.claim_type is ClaimType.QUALITATIVE and sup.claim.company == "AAPL"
    assert sup.claim.period is not None and sup.claim.period.fiscal_year == 2025
    assert sup.claim.id.endswith("-s") and ref.claim.id.endswith("-r")
    assert sup.claim.id[:-2] == ref.claim.id[:-2]
    (ev,) = sup.evidence
    assert (ev.kind, ev.accession, ev.section, ev.text_span) == (
        CitationKind.FILING, "0000320193-25-000079", "risk_factors", QUOTE,
    )  # fmt: skip
    # passage and company go in the user turn as data; the system prompt is fixed
    system, user = llm.calls[0]
    assert system.content == GOLD_SYSTEM and TEXT in user.content and "Apple Inc." in user.content


@pytest.mark.parametrize(
    ("gen", "reason"),
    [
        ({"skip": True}, "no_checkable_statement"),
        ({"quote": "Apple builds every single product in its own Asian plants."},
         "quote_not_in_passage"),
        ({"quote": "outsourcing partners"}, "quote_too_short"),
        ({"supported": "Outsourcing partners in Asia make most hardware in fiscal 2025."},
         "company_missing"),
        ({"refuted": "Apple makes its hardware in U.S. factories."}, "period_missing"),
        ({"refuted": "Apple said in fiscal 2024 it makes its hardware in U.S. factories."},
         "period_missing"),
        ({"refuted": "Apple said in fiscal 2025 that outsourcing partners in Asia make most of "
                     "its hardware."}, "claims_identical"),
    ],
)  # fmt: skip
def test_generated_claims_that_break_a_rule_are_rejected(
    gen: dict[str, object], reason: str
) -> None:
    from filingcheck.application.build_goldset import _Gen

    g = _Gen.model_validate_json(_gen(**gen))
    assert check_generated(_chunk(), APPLE, g) == reason


def test_quarter_passage_needs_the_quarter_in_both_claims() -> None:
    from filingcheck.application.build_goldset import _Gen

    q2 = _chunk(FiscalPeriod.Q2)
    g = _Gen.model_validate_json(_gen())
    assert check_generated(q2, APPLE, g) == "period_missing"
    g = _Gen.model_validate_json(
        _gen(
            supported="Apple said in the second quarter of fiscal 2025 that partners in Asia "
            "make most of its hardware.",
            refuted="Apple said in Q2 fiscal 2025 that it makes its hardware in U.S. factories.",
        )
    )
    assert check_generated(q2, APPLE, g) is None


def test_quote_match_ignores_whitespace_and_case_but_keeps_the_filing_text() -> None:
    from filingcheck.application.build_goldset import _Gen

    g = _Gen.model_validate_json(_gen(quote=QUOTE.upper().replace(" ", "  ")))
    assert check_generated(_chunk(), APPLE, g) is None


def test_llm_failures_are_rejections_not_crashes() -> None:
    kept, rejected = make_gold_claims(
        [(_chunk(), APPLE)], QueuedLLM([LLMOutputInvalidError("bad")])
    )
    assert kept == [] and rejected[0]["reason"] == "llm_output_invalid"
    assert rejected[0]["chunk_id"] == _chunk().id


def test_other_years_may_appear_as_long_as_the_claims_period_is_stated() -> None:
    # "founded in 1975", "its 2023 Form 10-K", "expected to close in 2026" are content, not
    # the claim's period
    from filingcheck.application.build_goldset import _Gen

    g = _Gen.model_validate_json(
        _gen(
            supported="Apple said in fiscal 2025, as in its 2023 filing, that partners in Asia "
            "make most of its hardware.",
        )
    )
    assert check_generated(_chunk(), APPLE, g) is None


# --- unsigned golden candidate set: numeric picks + validation against the stores ---------

from filingcheck.application.build_test_set import build_test_set  # noqa: E402
from tests.unit.application.test_build_test_set import FACTS  # noqa: E402


def _numeric() -> list:  # type: ignore[type-arg]
    return build_test_set({APPLE: FACTS}, seed=7, per_company=3)


def test_pick_numeric_takes_one_claim_per_kind_per_company_and_no_unreported_period() -> None:
    from filingcheck.application.build_goldset import numeric_kind, pick_numeric

    picked = pick_numeric(_numeric(), seed=1)
    kinds = [numeric_kind(c) for c in picked]
    assert sorted(kinds) == ["direction", "number", "period", "true"]
    assert all(c.evidence for c in picked)  # Not Enough Info rows carry no evidence: left out
    assert pick_numeric(_numeric(), seed=1) == picked  # seeded


def test_numeric_kind_groups_perturbations() -> None:
    from filingcheck.application.build_goldset import numeric_kind

    kinds = {numeric_kind(c) for c in _numeric()}
    assert kinds <= {"true", "number", "period", "direction", None}
    for c in _numeric():
        k = numeric_kind(c)
        if c.perturbation in ("small", "scale", "sign", "eps_swap", "number"):
            assert k == "number"
        if c.perturbation == "unreported_period":
            assert k is None
        if "-dir-" in c.claim.id:
            assert k == "direction"


class _Spans:
    def __init__(self, texts: dict[tuple[str, str], str]) -> None:
        self._texts = texts  # (accession, cik) -> chunk text

    def has_span(self, accession: str, cik: str, span: str) -> bool:
        text = self._texts.get((accession, cik))
        return text is not None and span in text


def _qual() -> list:  # type: ignore[type-arg]
    kept, _ = make_gold_claims([(_chunk(), APPLE)], QueuedLLM([_gen()]))
    return kept


def _validate(rows, spans=None):  # type: ignore[no-untyped-def]
    from filingcheck.application.build_goldset import validate_gold

    spans = spans or _Spans({("0000320193-25-000079", APPLE.cik): TEXT})
    return validate_gold(rows, {"AAPL": APPLE}, {APPLE.cik: FACTS}, spans)


def test_valid_numeric_and_text_rows_pass() -> None:
    from filingcheck.application.build_goldset import pick_numeric

    assert _validate([*_qual(), *pick_numeric(_numeric(), seed=1)]) == []


def test_text_span_must_be_verbatim_in_a_chunk_of_that_filing_and_company() -> None:
    sup = _qual()[0]
    ev = sup.evidence[0]
    tampered = sup.model_copy(
        update={"evidence": (ev.model_copy(update={"text_span": ev.text_span + " Always."}),)}
    )
    assert _validate([tampered]) == [f"{sup.claim.id}: span not in filing"]
    # same text, but the chunk belongs to another company
    other = _Spans({("0000320193-25-000079", "0000789019"): TEXT})
    assert _validate([sup], other) == [f"{sup.claim.id}: span not in filing"]


def test_xbrl_citation_must_match_a_stored_fact() -> None:
    from filingcheck.application.build_goldset import pick_numeric

    row = pick_numeric(_numeric(), seed=1)[0]
    ev = row.evidence[0]
    bad = row.model_copy(
        update={"evidence": (ev.model_copy(update={"value": ev.value + 1}), *row.evidence[1:])}
    )
    assert _validate([bad]) == [f"{row.claim.id}: xbrl fact not stored"]


def test_every_row_needs_evidence_and_a_period() -> None:
    sup = _qual()[0]
    no_ev = sup.model_copy(update={"evidence": ()})
    no_period = sup.model_copy(update={"claim": sup.claim.model_copy(update={"period": None})})
    assert _validate([no_ev, no_period]) == [
        f"{sup.claim.id}: no evidence",
        f"{sup.claim.id}: no period",
    ]
    unknown = sup.model_copy(update={"claim": sup.claim.model_copy(update={"company": "ZZZ"})})
    assert _validate([unknown]) == [f"{sup.claim.id}: unknown company"]
