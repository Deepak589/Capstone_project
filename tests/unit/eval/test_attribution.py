from filingcheck.domain.models import (
    Citation,
    CitationKind,
    Claim,
    ClaimType,
    Label,
    LabelledClaim,
    Prediction,
    SeenChunk,
)
from filingcheck.eval.attribution import attribute

S, R, N = Label.SUPPORTED, Label.REFUTED, Label.NOT_ENOUGH_INFO
QUOTE = "Suppliers in Asia are single sources for some components."


def _gold(label: Label, *, filing: bool = True) -> LabelledClaim:
    evidence = (
        (Citation(kind=CitationKind.FILING, accession="acc-1", text_span=QUOTE),)
        if filing and label is not N
        else ()
    )
    claim = Claim(id="c", text="claim", claim_type=ClaimType.QUALITATIVE)
    return LabelledClaim(claim=claim, label=label, evidence=evidence)


def _pred(label: Label, seen_text: str | None = None, *, accession: str = "acc-1", error=None):  # type: ignore[no-untyped-def]
    seen = (SeenChunk(accession=accession, chunk_id="k1", text=seen_text),) if seen_text else ()
    return Prediction(claim_id="c", label=label, confidence=0.5, seen=seen, error=error)


def test_right_label_is_correct() -> None:
    assert attribute(_gold(S), _pred(S)) == "correct"
    assert attribute(_gold(N), _pred(N)) == "correct"


def test_abstained_although_the_evidence_was_retrieved_is_refused_on_hit() -> None:
    p = _pred(N, f"Intro. {QUOTE.upper()}  More text.")  # case and spacing ignored
    assert attribute(_gold(S), p) == "refused_on_hit"


def test_abstained_without_the_evidence_is_a_retrieval_miss() -> None:
    assert attribute(_gold(S), _pred(N, "unrelated text")) == "retrieval_miss"
    assert attribute(_gold(S), _pred(N)) == "retrieval_miss"  # nothing retrieved at all
    # same quote but from another filing (another year) is still a miss
    assert attribute(_gold(S), _pred(N, QUOTE, accession="acc-2")) == "retrieval_miss"


def test_wrong_verdict_is_answered_wrong() -> None:
    assert attribute(_gold(S), _pred(R, QUOTE)) == "answered_wrong"
    assert attribute(_gold(R), _pred(S)) == "answered_wrong"


def test_answering_a_silent_claim_is_answered_wrong() -> None:
    assert attribute(_gold(N), _pred(S, "some text")) == "answered_wrong"


def test_abstaining_on_a_numeric_gold_has_no_retrieval_story() -> None:
    xbrl_gold = _gold(S, filing=False).model_copy(update={"label": S})
    assert attribute(xbrl_gold, _pred(N)) == "abstained"


def test_verifier_error_is_its_own_bucket() -> None:
    assert attribute(_gold(S), _pred(N, error="LLMError")) == "error"
