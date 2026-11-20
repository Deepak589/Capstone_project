"""Adapter: EDGAR filing HTML (10-K / 10-Q, iXBRL) -> text blocks -> sections.

Stdlib only. Tables become one block each (cells joined with " | ", rows with newlines) so the
chunker can keep them whole and mark them. Sections are found by "Item N." headings and mapped
by title, not number: 10-Q Part I Item 1 is the financial statements but Part II Item 1 is
legal proceedings. A table of contents repeats every heading, so for each section the longest
span wins.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

from filingcheck.domain.retrieval import Block, FilingSection, Section

_BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table"}
_SKIP_TAGS = {"script", "style", "ix:header", "head", "title"}
_HEADING = re.compile(r"^item\s+(\d{1,2}[a-z]?)\s*[.:\-—–]\s*(.*)$", re.IGNORECASE)
_PART = re.compile(r"^part\s+(i{1,3}|iv)\b", re.IGNORECASE)
_MAX_HEADING_LEN = 150  # longer blocks are body text that mentions an item


def _clean(text: str) -> str:
    return re.sub(r"[ \t\r\f\v  ​]+", " ", text).strip()


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._text: list[str] = []
        self._skip = 0
        self._table = 0
        self._rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def _flush(self) -> None:
        text = _clean("".join(self._text))
        self._text = []
        if text:
            self.blocks.append(Block(text=text))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "table":
            if self._table == 0:
                self._flush()
                self._rows = []
            self._table += 1
        elif self._table and tag == "tr":
            self._rows.append([])
        elif self._table and tag in ("td", "th"):
            self._cell = []
        elif not self._table and tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag == "table" and self._table:
            self._table -= 1
            if self._table == 0:
                rows = [" | ".join(r) for r in self._rows if r]
                if rows:
                    self.blocks.append(Block(text="\n".join(rows), is_table=True))
        elif self._table and tag in ("td", "th") and self._cell is not None:
            cell = _clean("".join(self._cell))
            if cell and self._rows:
                self._rows[-1].append(cell)
            self._cell = None
        elif not self._table and tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._table:
            if self._cell is not None:
                self._cell.append(data)
        else:
            self._text.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def html_to_blocks(html: str) -> list[Block]:
    parser = _Parser()
    parser.feed(html)
    parser.close()
    return parser.blocks


def _section_for(title: str) -> Section:
    t = title.lower().replace("’", "'")
    if "exhibit" in t:
        return Section.OTHER
    if "risk factors" in t:
        return Section.RISK_FACTORS
    if "management's discussion" in t or "discussion and analysis" in t:
        return Section.MDNA
    if "market risk" in t:
        return Section.MARKET_RISK
    if "financial statements" in t:
        return Section.FINANCIAL_STATEMENTS
    if t.startswith("business"):
        return Section.BUSINESS
    return Section.OTHER


def _heading(b: Block) -> re.Match[str] | None:
    """An "Item N." heading line. Some filers (Amazon, Cisco) lay each heading out as a
    one-row table ("Item 1A. | Risk Factors"); a multi-row table (a ToC) is never a heading."""
    text = b.text
    if b.is_table:
        if "\n" in text:
            return None
        text = text.replace(" | ", " ")
    return None if len(text) > _MAX_HEADING_LEN else _HEADING.match(text)


@dataclass
class _Heading:
    line: int  # the "Item N." block
    index: int  # first content block
    title: str
    section: Section
    end: int = 0


def split_sections(blocks: list[Block]) -> list[FilingSection]:
    """Content between consecutive item headings. Blocks before the first heading (cover page)
    and PART headings are dropped. Per section, only the longest span is kept (skips the ToC)."""
    heads: list[_Heading] = []
    bounds: list[int] = []  # every heading or PART line ends the span before it
    i = 0
    while i < len(blocks):
        b = blocks[i]
        m = _heading(b)
        if m is None:
            if not b.is_table and _PART.match(b.text) and len(b.text) <= _MAX_HEADING_LEN:
                bounds.append(i)
            i += 1
            continue
        bounds.append(i)
        rest = m[2].strip()
        start = i + 1
        if not rest and start < len(blocks) and not blocks[start].is_table:
            rest, start = blocks[start].text, start + 1  # title on its own line (ToC style)
        title = _clean(f"Item {m[1]}. {rest}")
        heads.append(_Heading(i, start, title, _section_for(rest)))
        i = start
    for h in heads:
        h.end = min((b for b in bounds if b >= h.index), default=len(blocks))

    best: dict[object, _Heading] = {}
    for h in heads:
        span = blocks[h.index : h.end]
        if not any(re.search("[A-Za-z]", blk.text) for blk in span):
            continue  # ToC entry: only a page number follows
        key: object = h.section if h.section is not Section.OTHER else h.title.lower()
        if key not in best or h.end - h.index > best[key].end - best[key].index:
            best[key] = h
    out = [
        (
            h.index,
            FilingSection(section=h.section, title=h.title, blocks=tuple(blocks[h.index : h.end])),
        )
        for h in best.values()
    ]

    # Text outside every kept span (bank-style 10-Ks put the annual report under their own
    # headings) stays searchable as OTHER: section only boosts ranking, so nothing is dropped.
    # ponytail: no non-"Item" heading detection; add if bank filings need section boosts.
    used = {j for h in best.values() for j in range(h.index, h.end)}
    used |= {j for h in heads for j in range(h.line, h.index)}
    used |= set(bounds)
    # No Item or PART line at all (Intel, GE, McDonald's: Items only in a cross-reference index
    # table) -> the whole document is one OTHER section, cover page included.
    run: list[int] = []
    for j in range(bounds[0] if bounds else 0, len(blocks) + 1):
        if j < len(blocks) and j not in used:
            run.append(j)
            continue
        if run and any(re.search("[A-Za-z]", blocks[k].text) for k in run):
            out.append(
                (
                    run[0],
                    FilingSection(
                        section=Section.OTHER, title="", blocks=tuple(blocks[k] for k in run)
                    ),
                )
            )
        run = []
    return [s for _, s in sorted(out, key=lambda x: x[0])]
