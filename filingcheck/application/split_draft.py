"""Draft text -> one claim per sentence. No LLM: the verifier extracts fields from each claim.

ponytail: regex sentence split. "U.S. Revenue rose ..." can split after "U.S."; replace with an
LLM claim extractor (PLAN.md Sprint 2) when a real article shows it matters.
"""

from __future__ import annotations

import re

from filingcheck.domain.models import Claim, ClaimType

MIN_WORDS = 3
_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'$(])|\n+")


def split_draft(draft: str) -> list[Claim]:
    claims: list[Claim] = []
    cuts = [0]
    for m in _BOUNDARY.finditer(draft):
        cuts += [m.start(), m.end()]
    cuts.append(len(draft))
    for start, end in zip(cuts[::2], cuts[1::2], strict=True):
        raw = draft[start:end]
        text = raw.strip()
        if len(text.split()) < MIN_WORDS:
            continue
        begin = start + raw.index(text)
        claims.append(
            Claim(
                id=f"c{len(claims) + 1}",
                text=text,
                claim_type=ClaimType.NUMERIC if re.search(r"\d", text) else ClaimType.QUALITATIVE,
                char_start=begin,
                char_end=begin + len(text),
            )
        )
    return claims
