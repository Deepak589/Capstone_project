from filingcheck.application.split_draft import split_draft
from filingcheck.domain.models import ClaimType


def test_one_claim_per_sentence_with_ids_and_types() -> None:
    claims = split_draft(
        "Apple reported revenue of $94.9 billion in fiscal 2024. "
        "Management said supply chain risk remains elevated."
    )
    assert [c.id for c in claims] == ["c1", "c2"]
    assert claims[0].text == "Apple reported revenue of $94.9 billion in fiscal 2024."
    assert claims[0].claim_type is ClaimType.NUMERIC
    assert claims[1].claim_type is ClaimType.QUALITATIVE


def test_decimal_points_do_not_split_a_sentence() -> None:
    claims = split_draft("Net income was $1.5 billion, up 3.2% from last year.")
    assert len(claims) == 1


def test_fragments_and_blank_lines_are_dropped() -> None:
    assert split_draft("Wow.\n\n  \nIt rose.") == []


def test_char_offsets_point_into_the_draft() -> None:
    draft = "Intro line here for context. Revenue grew 5% in fiscal 2024."
    claim = split_draft(draft)[-1]
    assert claim.char_start is not None and claim.char_end is not None
    assert draft[claim.char_start : claim.char_end] == claim.text
