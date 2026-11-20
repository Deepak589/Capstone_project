"""Reading numbers and periods out of claim text, and the rounding rule for matching them.

Pure functions, no LLM. The paraphrase checker and the numeric verifier share these, so
"$10.9bn", "a net loss of" and "second quarter" mean the same thing in both.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from filingcheck.domain.models import Company, Metric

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
# Scope guard (19 Nov). XBRL metrics here are company-level, and the numeric path checks only
# number, direction and period; these phrases mean the claim says more than that.
# ponytail: keyword lists, no NER. Brands with no scope word ("Januvia sales fell") are caught
# after extraction by `scoped_metric`, once the company is known.
# Tuned to 0 hits on all 12,316 numeric claims in data/testsets (19 Nov); "international"
# alone is out (HONEYWELL INTERNATIONAL), "US" is case-sensitive (the pronoun "us").
SUB_SCOPE = re.compile(
    r"(?i:\b(segments?|divisions?|business (units?|lines?)|brands?|categor(y|ies)"
    r"|product (lines?|categor\w+|sales|revenues?|groups?)"
    r"|international (sales|revenues?|operations|markets?|business(?! machines))"
    r"|regions?|regional|geograph\w*|worldwide|domestic(ally)?|overseas|united states"
    r"|north america|latin america|americas|europe\w*|asia\w*|china|japan|canada)\b"
    r"|\b(sales|revenues?) (of|from) (?!\$))"
    r"|\b(U\.S\.|US|EMEA|APAC)(?!\w)"
)
_ADJ = (
    r"(lower|higher|stronger|weaker|strong|weak|increased|decreased|reduced|improved|rising"
    r"|falling|declining|robust|solid|softer|soft|favou?rable|unfavou?rable|better|worse)"
)
# "on/as/given/amid" only before a change adjective ("on lower input costs"), "following" only
# before a deal; bare "offset" and "largely in line" are not causes (probe, 20 Nov).
CAUSAL = re.compile(
    r"\b(because|due to|driven|owing to|thanks to|attribut\w+ to|as a result of|caused by"
    r"|result(ed|ing)? from|reflect\w*|led by|fu?el+ed by|on the back of"
    r"|(partly|partially|largely) offset|primarily|mainly|largely(?! in line)"
    rf"|(on|as|given|amid) {_ADJ}"
    r"|following (the|its|a|an) (sale|acquisition|merger|spin\w*|divest\w*|disposal|purchase))\b",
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


_NAME_STOP = {"INC", "CORP", "CORPORATION", "COMPANY", "CO", "LTD", "LIMITED", "GROUP"}
_NAME_STOP |= {"HOLDINGS", "THE", "PLC", "COM", "NEW"}


def names_company(company: Company, text: str) -> bool:
    """The text itself names this company: its ticker, or a distinctive word of its SEC name.
    Stops an LLM-guessed ticker from checking the claim against the wrong company."""
    if company.ticker and re.search(rf"\b{re.escape(company.ticker)}\b", text):
        return True
    both = text + " " + re.sub("['’]", "", text)  # "McDonald's" also names MCDONALDS
    words = re.findall(r"[A-Za-z0-9&]+", company.name)
    return any(
        len(w) >= 3
        and w.upper() not in _NAME_STOP
        and re.search(rf"\b{re.escape(w)}\b", both, re.IGNORECASE)
        for w in words
    )


_EPS = r"per (basic |diluted )?share|\ba share\b|/share|\bEPS\b"
# How each metric is worded in a claim. Shared with the paraphrase checker.
METRIC_WORDS = {
    Metric.REVENUE: r"revenue|\bsales\b|top[- ]line|turnover",
    Metric.NET_INCOME: r"net (income|profit|earnings|loss)|bottom[- ]line|\bprofit\b"
    r"|\bearn(ed|ings)?\b|\blost\b|\bloss\b",
    Metric.OPERATING_INCOME: r"operating (income|profit|loss|earnings)",
    Metric.EPS_BASIC: _EPS,
    Metric.EPS_DILUTED: _EPS,
    Metric.TOTAL_ASSETS: r"\bassets\b",
    Metric.TOTAL_LIABILITIES: r"\bliabilities\b",
    Metric.CASH: r"\bcash\b",
    Metric.OPERATING_CASH_FLOW: r"cash flow|cash from operations|operating activities"
    r"|cash (generated|provided) (by|from)",
    Metric.RND_EXPENSE: r"r ?& ?d|research and development|research (spending|costs|expense)",
}
# Words that may stand right before the metric and still mean the whole company.
_GENERIC = {"the", "its", "their", "our", "'s", "’s", "'", "’", "total", "net", "consolidated"}
_GENERIC |= {"annual", "quarterly", "full", "fiscal", "fy", "year", "quarter", "first", "second"}
_GENERIC |= {"third", "fourth", "reported", "gaap", "overall", "company", "record", "basic"}
_GENERIC |= {"diluted", "operating", "earnings", "income", "profit", "cash", "flow", "flows"}
_GENERIC |= {"research", "development", "expense", "expenses", "r&d", "per", "share", "eps"}
_GENERIC |= {"revenue", "revenues", "sales", "assets", "liabilities", "equivalents"}
# The closed set of words that may come before that run: articles, prepositions and reporting
# verbs seen in our 13,342 numeric claims. Anything else ("iPhone", "automotive", "cloud") is
# read as a qualifier, so an unseen verb abstains: safe, at some recall cost.
_LINK = {"a", "an", "of", "in", "on", "into", "for", "with", "as", "at", "by", "from", "to"}
_LINK |= {"that", "and", "or", "than", "while", "was", "were", "is", "posted", "posts", "post"}
_LINK |= {"delivered", "delivers", "carried", "showed", "shows", "show", "had", "has", "held"}
_LINK |= {"holds", "generated", "generates", "generate", "saw", "booked", "book", "trimmed"}
_LINK |= {"recorded", "logged", "spent", "poured", "produced", "earned", "achieved", "reached"}
_LINK |= {"reports", "report", "cut", "raised", "lifted", "lowered", "extending"}
_SKIP = {"(", ")", "[", "]", '"', "“", "”", "/", ".", "$"}  # "(VZ)", "Inc.", "/NEW", "$VZ"
_BOUNDARY = {",", ";", ":", "—", "-", "–"}
_WORD = re.compile(r"['’]s?|[\w&]+(?:-[\w&]+)*|[^\w\s]")


def scoped_metric(text: str, metric: Metric, company: Company) -> bool:
    """True unless every mention of `metric` in the claim's first clause is bare: preceded only
    by the company's own name/ticker and generic words ("Apple's total net sales"). Any other
    qualifier ("iPhone sales", "Tesla's automotive revenue", "data center revenue") narrows the
    metric below the company. No mention at all also counts as scoped (fail closed).
    ponytail: word lists, no parser. A qualifier after the metric ("revenue at the cloud unit",
    "cash, cash equivalents, and marketable securities") or a brand made of the company's own
    name plus punctuation ("Disney+ revenue") still passes; a parser if real articles show it."""
    names = {w.lower() for w in re.findall(r"[A-Za-z0-9&]+", company.name)}
    names |= {company.ticker.lower()} if company.ticker else set()
    # "McDonald's" names MCDONALDS: keep that 's as part of the name, not a possessive
    text = re.sub(
        r"(\w+)['’]s\b", lambda m: m[1] + "s" if (m[1] + "s").lower() in names else m[0], text
    )

    def generic(word: str) -> bool:
        w = word.lower()
        if w in _GENERIC or w in names or UP.fullmatch(w) or DOWN.fullmatch(w):
            return True
        if re.fullmatch(r"(19|20)\d\d|q[1-4]|fy\d+", w):
            return True
        return "-" in w and all(generic(part) for part in w.split("-"))

    mentions = list(re.finditer(METRIC_WORDS[metric], text, re.IGNORECASE))
    if not mentions:
        return True
    clause = re.search(r"[,;:—]", text[mentions[0].end() :])  # later commentary is not the claim
    cut = mentions[0].end() + clause.start() if clause else len(text)
    for m in mentions:
        if m.start() >= cut:
            break
        before = re.sub(r"\$\s?([-−–])", r"\1$", text[: m.start()])  # "$-0.67" as "-$0.67"
        words = _WORD.findall(AMOUNT.sub(" , ", before))  # an amount ends the run
        while words and (generic(words[-1]) or words[-1] in _SKIP):
            words.pop()
        if words and words[-1] not in _BOUNDARY and words[-1] not in _LINK:
            return True  # "iPhone", "Model 3", "(GCP)", "U.K."; capitals never match _LINK
    return False
