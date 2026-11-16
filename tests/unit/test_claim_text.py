from decimal import Decimal

import pytest

from filingcheck.domain.claim_text import Amount, Match, compare, parse_amount, quarters_in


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
