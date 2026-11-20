"""Section-aware chunker: paragraphs packed up to `max_chars`, never across a section; each
table is its own chunk (split by rows if long), marked `is_table`.

Chunk text is verbatim filing text (no headers or summaries added), because cited spans are
validated against it. Context for embedding (company, form, section title) is added at embed
time, not stored in the text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from filingcheck.domain.retrieval import Chunk, ChunkMetadata, Filing, FilingSection

CHUNKER_VERSION = "section-v1"
MAX_CHARS = 2000  # ~450 tokens: small enough to point at one passage, big enough for context
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _pieces(text: str, max_chars: int) -> list[str]:
    """A paragraph as pieces of at most `max_chars`, split at sentence ends where possible."""
    if len(text) <= max_chars:
        return [text]
    out: list[str] = []
    cur = ""
    for sentence in _SENTENCE_END.split(text):
        for part in (sentence[i : i + max_chars] for i in range(0, len(sentence), max_chars)):
            if cur and len(cur) + 1 + len(part) <= max_chars:
                cur += " " + part
            else:
                if cur:
                    out.append(cur)
                cur = part
    if cur:
        out.append(cur)
    return out


def _table_pieces(text: str, max_chars: int) -> list[str]:
    # ponytail: a single row longer than max_chars stays whole; fine for SEC tables so far.
    out: list[str] = []
    cur = ""
    for row in text.split("\n"):
        if cur and len(cur) + 1 + len(row) > max_chars:
            out.append(cur)
            cur = row
        else:
            cur = f"{cur}\n{row}" if cur else row
    if cur:
        out.append(cur)
    return out


def _section_texts(section: FilingSection, max_chars: int) -> Iterable[tuple[str, bool]]:
    cur = ""
    for block in section.blocks:
        if block.is_table:
            if cur:
                yield cur, False
                cur = ""
            for piece in _table_pieces(block.text, max_chars):
                yield piece, True
            continue
        for piece in _pieces(block.text, max_chars):
            if cur and len(cur) + 2 + len(piece) <= max_chars:
                cur += "\n\n" + piece
            else:
                if cur:
                    yield cur, False
                cur = piece
    if cur:
        yield cur, False


def chunk_filing(
    filing: Filing, sections: Iterable[FilingSection], *, max_chars: int = MAX_CHARS
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in sections:
        for text, is_table in _section_texts(section, max_chars):
            index = len(chunks)
            chunks.append(
                Chunk(
                    id=f"{filing.accession}:{CHUNKER_VERSION}:{index}",
                    text=text,
                    metadata=ChunkMetadata(
                        cik=filing.cik,
                        ticker=filing.ticker,
                        form=filing.form,
                        accession=filing.accession,
                        filed=filing.filed,
                        fiscal_year=filing.fiscal_year,
                        fiscal_period=filing.fiscal_period,
                        period_end=filing.period_end,
                        section=section.section,
                        section_title=section.title,
                        is_table=is_table,
                        chunk_index=index,
                    ),
                )
            )
    return chunks


def embedding_text(chunk: Chunk) -> str:
    """What gets embedded: a context line, then the verbatim text. Filings repeat paragraphs
    across years and companies, so the vector must know whose filing and which period it is."""
    m = chunk.metadata
    who = m.ticker or m.cik
    head = f"{who} {m.form} fiscal {m.fiscal_year} {m.fiscal_period.value} | {m.section_title}"
    return f"{head}\n{chunk.text}"
