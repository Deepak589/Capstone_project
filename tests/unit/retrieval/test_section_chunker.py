from datetime import date

from filingcheck.domain.models import FiscalPeriod
from filingcheck.domain.retrieval import Block, Filing, FilingSection, Section
from filingcheck.retrieval.chunking.section_chunker import CHUNKER_VERSION, chunk_filing

FILING = Filing(
    cik="0000320193",
    ticker="AAPL",
    form="10-K",
    accession="0000320193-26-000026",
    filed=date(2026, 11, 3),
    fiscal_year=2026,
    fiscal_period=FiscalPeriod.FY,
    period_end=date(2026, 9, 26),
    url="https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm",
)


def _sec(section: Section, *blocks: Block, title: str = "Item X. Title") -> FilingSection:
    return FilingSection(section=section, title=title, blocks=blocks)


def _p(text: str) -> Block:
    return Block(text=text)


def test_paragraphs_pack_up_to_the_limit_without_crossing_sections() -> None:
    risk = _sec(Section.RISK_FACTORS, _p("a" * 40), _p("b" * 40), _p("c" * 40), title="Item 1A.")
    mdna = _sec(Section.MDNA, _p("d" * 10))
    chunks = chunk_filing(FILING, [risk, mdna], max_chars=90)
    assert [c.text for c in chunks] == ["a" * 40 + "\n\n" + "b" * 40, "c" * 40, "d" * 10]
    assert [c.metadata.section for c in chunks] == [Section.RISK_FACTORS] * 2 + [Section.MDNA]
    assert [c.metadata.chunk_index for c in chunks] == [0, 1, 2]
    m = chunks[0].metadata
    assert (m.cik, m.form, m.accession, m.fiscal_year, m.fiscal_period, m.section_title) == (
        "0000320193",
        "10-K",
        "0000320193-26-000026",
        2026,
        FiscalPeriod.FY,
        "Item 1A.",
    )
    assert chunks[0].id == f"0000320193-26-000026:{CHUNKER_VERSION}:0"


def test_long_paragraph_splits_on_sentences() -> None:
    text = "First sentence here. Second sentence here. Third one."
    chunks = chunk_filing(FILING, [_sec(Section.MDNA, _p(text))], max_chars=45)
    assert [c.text for c in chunks] == ["First sentence here. Second sentence here.", "Third one."]


def test_a_sentence_longer_than_the_limit_is_hard_split() -> None:
    chunks = chunk_filing(FILING, [_sec(Section.MDNA, _p("x" * 25))], max_chars=10)
    assert [c.text for c in chunks] == ["x" * 10, "x" * 10, "x" * 5]


def test_tables_are_their_own_marked_chunks_split_by_rows() -> None:
    table = Block(text="Net sales | 391,035\nCost | 210,352\nGross margin | 180,683", is_table=True)
    sec = _sec(Section.MDNA, _p("Before."), table, _p("After."))
    chunks = chunk_filing(FILING, [sec], max_chars=40)
    assert [(c.text, c.metadata.is_table) for c in chunks] == [
        ("Before.", False),
        ("Net sales | 391,035\nCost | 210,352", True),
        ("Gross margin | 180,683", True),
        ("After.", False),
    ]


def test_every_chunk_text_is_verbatim_filing_text() -> None:
    # citations are validated against chunk text, so the chunker must not add or rewrite text
    blocks = [_p("Alpha beta. Gamma delta epsilon."), _p("Zeta.")]
    chunks = chunk_filing(FILING, [_sec(Section.MDNA, *blocks)], max_chars=20)
    source = "\n\n".join(b.text for b in blocks)
    for c in chunks:
        for piece in c.text.split("\n\n"):
            assert piece in source
