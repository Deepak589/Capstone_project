"""Retriever-independent check of the silent sheet: is the named 10-K indexed, and do the
claim's rarest words appear in it at all? (SQL only, no LLM.)"""

import json
import re
from pathlib import Path

import psycopg

from filingcheck.config import Settings

STOP = set(
    [
        "in",
        "its",
        "fiscal",
        "10-k",
        "stated",
        "that",
        "it",
        "has",
        "the",
        "a",
        "an",
        "of",
        "to",
        "and",
        "for",
        "with",
        "plans",
        "operates",
        "company",
        "companys",
        "own",
        "as",
        "by",
        "from",
        "or",
        "on",
        "at",
        "is",
        "are",
        "be",
        "will",
        "have",
        "formed",
        "launch",
        "operate",
    ]
)
con = psycopg.connect(Settings().database_url)
LINES = Path("data/testsets/gold/silent_pilot_asof2026-11-03.jsonl").read_text().splitlines()
for line in LINES:
    c = json.loads(line)["claim"]
    fy, t = c["period"]["fiscal_year"], c["company"]
    n = con.execute(
        "select count(*) from chunks where ticker=%s and fiscal_year=%s and form='10-K'", (t, fy)
    ).fetchone()[0]
    words = [w for w in re.findall(r"[a-z]{5,}", c["text"].lower()) if w not in STOP]
    words = sorted(set(words), key=len, reverse=True)[:4]
    hits = {
        w: con.execute(
            "select count(*) from chunks where ticker=%s and fiscal_year=%s and form='10-K'"
            " and text ilike %s",
            (t, fy, f"%{w}%"),
        ).fetchone()[0]
        for w in words
    }
    print(t, fy, "chunks", n, hits, "|", c["text"][-70:])
