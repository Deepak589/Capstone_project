from filingcheck.adapters.sec.filing_text import html_to_blocks, split_sections
from filingcheck.domain.retrieval import Block, Section

TEN_K = """<html><body>
<ix:header><ix:hidden>dei:DocumentFiscalYearFocus 2026</ix:hidden></ix:header>
<div>Table of Contents</div>
<div>Item 1.</div><div>Business</div><div>1</div>
<div>Item 1A.</div><div>Risk Factors</div><div>5</div>
<div>Item 7.</div><div>Management&#8217;s Discussion and Analysis</div><div>20</div>
<div>Item 1.&#160;&#160;Business</div>
<p>The Company designs smartphones.</p>
<div>Item 1A.&#160;&#160;Risk Factors</div>
<p>The Company&#8217;s business depends on <span>suppliers</span> in Asia.</p>
<p>See Item 7 of this Form 10-K for more detail on results of operations.</p>
<div>Item 7.&#160;&#160;Management&#8217;s Discussion and Analysis of Financial Condition</div>
<p>Net sales grew.</p>
<table><tr><td>Net sales</td><td>$</td><td>391,035</td></tr>
<tr><td>Cost</td><td></td><td>210,352</td></tr></table>
<script>var x = 1;</script>
<div>ITEM 15. EXHIBITS AND FINANCIAL STATEMENT SCHEDULES</div><p>Exhibit list.</p>
</body></html>"""

TEN_Q = """<html><body>
<div>PART I &#8212; FINANCIAL INFORMATION</div>
<div>Item 1. Financial Statements</div><p>Balance sheet.</p>
<div>Item 2. Management&#8217;s Discussion and Analysis</div><p>Revenue fell.</p>
<div>Item 3. Quantitative and Qualitative Disclosures About Market Risk</div><p>FX risk.</p>
<div>PART II &#8212; OTHER INFORMATION</div>
<div>Item 1. Legal Proceedings</div><p>Lawsuits.</p>
<div>Item 1A. Risk Factors</div><p>No material changes.</p>
</body></html>"""


def test_blocks_drop_hidden_xbrl_and_scripts_and_mark_tables() -> None:
    blocks = html_to_blocks(TEN_K)
    texts = [b.text for b in blocks]
    assert not any("DocumentFiscalYearFocus" in t or "var x" in t for t in texts)
    assert "The Company’s business depends on suppliers in Asia." in texts  # inline tags joined
    assert Block(text="Net sales | $ | 391,035\nCost | 210,352", is_table=True) in blocks
    assert "Item 1. Business" in texts  # nbsp runs collapse to one space


def test_sections_skip_table_of_contents_and_map_titles() -> None:
    secs = split_sections(html_to_blocks(TEN_K))
    assert [s.section for s in secs] == [
        Section.BUSINESS,
        Section.RISK_FACTORS,
        Section.MDNA,
        Section.OTHER,
    ]
    risk = secs[1]
    assert risk.title == "Item 1A. Risk Factors"
    # an in-text reference to "Item 7" doesn't start a new section
    assert [b.text for b in risk.blocks] == [
        "The Company’s business depends on suppliers in Asia.",
        "See Item 7 of this Form 10-K for more detail on results of operations.",
    ]
    assert any(b.is_table for b in secs[2].blocks)


def test_ten_q_items_map_by_title_not_number() -> None:
    secs = split_sections(html_to_blocks(TEN_Q))
    assert [s.section for s in secs] == [
        Section.FINANCIAL_STATEMENTS,
        Section.MDNA,
        Section.MARKET_RISK,
        Section.OTHER,  # Part II Item 1 Legal Proceedings, not financial statements
        Section.RISK_FACTORS,
    ]
    assert secs[0].blocks[-1].text == "Balance sheet."  # PART II heading is not content


def test_no_item_headings_keeps_whole_document_as_other() -> None:
    # Intel, GE and McDonald's 10-Ks put the "Item N." list only in a cross-reference index
    # table at the end; the body has no Item or PART heading lines. Was [] -> 0 chunks.
    html = """<p>Revenue was $53.1 billion.</p><p>Foundry losses widened.</p>
    <table><tr><td>Item 1.</td><td>Business</td><td>Pages 3-5</td></tr>
    <tr><td>Item 1A.</td><td>Risk Factors</td><td>Pages 40-55</td></tr></table>"""
    blocks = html_to_blocks(html)
    secs = split_sections(blocks)
    assert [(s.section, s.title, s.blocks) for s in secs] == [(Section.OTHER, "", tuple(blocks))]


def test_text_outside_item_sections_is_kept_as_other() -> None:
    # Bank-style 10-K: a short cross-reference index, then the annual report under its own
    # headings. Section is only a ranking boost, so no text may be dropped.
    html = """<div>Item 1A. Risk Factors</div><p>See pages 9-40.</p>
    <div>Item 7. Management's Discussion and Analysis</div><p>See pages 50-150.</p>
    <div>Item 1A. Risk Factors</div><p>Credit risk is our largest exposure.</p>
    <p>Market risk follows.</p>
    <div>Item 7. Management's Discussion and Analysis</div><p>Short.</p>
    <p>Net interest income rose.</p>"""
    secs = split_sections(html_to_blocks(html))
    flat = [(s.section, b.text) for s in secs for b in s.blocks]
    for text in (
        "See pages 9-40.",
        "Net interest income rose.",
        "Credit risk is our largest exposure.",
    ):
        assert any(t == text for _, t in flat), text
    assert (Section.RISK_FACTORS, "Credit risk is our largest exposure.") in flat
    assert not any(t.startswith("Item ") for _, t in flat)  # headings are not content


def test_headings_laid_out_as_one_row_tables_are_found() -> None:
    # Amazon and Cisco put "Item 1A. | Risk Factors" in a one-row table
    html = """<table><tr><td>Item 1A.</td><td>Risk Factors</td></tr>
    <tr><td>Item 7.</td><td>MD&amp;A</td></tr></table>
    <table><tr><td>Item 1A.</td><td>Risk Factors</td></tr></table><p>Supply risk.</p><p>More.</p>
    <table><tr><td>Item 7.</td><td>Management&#8217;s Discussion and Analysis</td></tr></table>
    <p>Sales grew.</p>"""
    secs = split_sections(html_to_blocks(html))
    assert [(s.section, s.title) for s in secs] == [
        (Section.RISK_FACTORS, "Item 1A. Risk Factors"),
        (Section.MDNA, "Item 7. Management’s Discussion and Analysis"),
    ]
    assert [b.text for b in secs[0].blocks] == ["Supply risk.", "More."]
