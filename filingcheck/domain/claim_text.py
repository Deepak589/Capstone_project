"""Reading numbers and periods out of claim text, and the rounding rule for matching them.

Pure functions, no LLM. The paraphrase checker and the numeric verifier share these, so
"$10.9bn", "a net loss of" and "second quarter" mean the same thing in both.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

SCALE = {"billion": 10**9, "bn": 10**9, "b": 10**9, "million": 10**6, "mn": 10**6}
SCALE |= {"mln": 10**6, "m": 10**6, "thousand": 10**3, "k": 10**3}
AMOUNT = re.compile(
    r"(?P<neg>[-−–])?\s?\$\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<scale>billion|bn|b|million|mln|mn|m|thousand|k)?\b",
    re.IGNORECASE,
)
LOSS = re.compile(r"\bloss(es)?\b|\blost\b|\bnegative\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(not|no|never|neither|nor)\b|n't\b", re.IGNORECASE)
UP = re.compile(
    r"\b(increas\w*|rose|rise[sn]?|rising|gr[eo]w\w*|gain\w*|climb\w*|jump\w*|higher|up"
    r"|more|larger|bigger)\b",
    re.IGNORECASE,
)
DOWN = re.compile(
    r"\b(decreas\w*|fell|fall\w*|declin\w*|drop\w*|lower|down|shr[aiu]nk\w*|slid\w*|dipped|dip"
    r"|less|smaller|contract\w*)\b",
    re.IGNORECASE,
)
_QUARTER = {"first": "Q1", "second": "Q2", "third": "Q3", "fourth": "Q4"}
_QUARTER_WORD = re.compile(r"\b(first|second|third|fourth)[- ]quarter\b", re.IGNORECASE)


@dataclass(frozen=True)
class Amount:
    """A dollar amount as written. `precision` is the place value of its last digit;
    `coarse` also treats trailing integer zeros as rounding ("$10,900 million" might be
    exact to $1M or rounded to $100M), so a match only at `coarse` is ambiguous."""

    value: Decimal
    precision: Decimal
    coarse: Decimal


class Match(Enum):
    MATCH = "match"
    AMBIGUOUS = "ambiguous"
    MISMATCH = "mismatch"


def parse_amount(text: str) -> Amount | None:
    """The first dollar amount in `text`, signed by a written minus only (loss wording is the
    caller's call), or None."""
    m = AMOUNT.search(text)
    if m is None:
        return None
    digits = m["num"].replace(",", "")
    scale = Decimal(SCALE.get((m["scale"] or "").lower(), 1))
    value = Decimal(digits) * scale
    if "." in digits:
        precision = Decimal(10) ** -len(digits.split(".")[1]) * scale
        coarse = precision
    else:
        precision = scale
        coarse = Decimal(10) ** (len(digits) - len(digits.rstrip("0"))) * scale
    return Amount(value=-value if m["neg"] else value, precision=precision, coarse=coarse)


def compare(claimed: Amount, actual: Decimal) -> Match:
    """Match when the filed value rounds to the stated figure (|diff| <= half the last
    digit, inclusive). A sign difference is always a mismatch."""
    diff = abs(actual - claimed.value)
    if diff <= claimed.precision / 2:
        return Match.MATCH
    if diff <= claimed.coarse / 2:
        return Match.AMBIGUOUS
    return Match.MISMATCH


def normalize_quarters(text: str) -> str:
    """'second quarter' / 'second-quarter' -> 'Q2'."""
    return _QUARTER_WORD.sub(lambda m: _QUARTER[m[1].lower()], text)


def quarters_in(text: str) -> set[str]:
    return set(re.findall(r"\bQ[1-4]\b", normalize_quarters(text)))
