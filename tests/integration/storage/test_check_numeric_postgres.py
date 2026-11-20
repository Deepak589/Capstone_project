"""The numeric verifier against facts in real Postgres, with the real SEC company resolver
(canned ticker file) and an oracle extractor built from the gold claim metadata. With perfect
extraction, every decision left is code, so every template label must be reproduced exactly."""

import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
from filingcheck.adapters.sec.endpoints import COMPANY_TICKERS_URL
from filingcheck.adapters.sec.xbrl import normalize_companyfacts
from filingcheck.adapters.storage.postgres import PostgresFactRepository
from filingcheck.application.build_test_set import build_test_set
from filingcheck.application.check_numeric import NumericVerifier
from filingcheck.bootstrap import default_verifier_factory
from filingcheck.config import Settings
from filingcheck.domain.claim_text import AMOUNT, UP
from filingcheck.domain.llm import LLMResult, Message
from filingcheck.domain.models import Company, Label, LabelledClaim
from filingcheck.eval.metrics import blind
from tests.fakes import RecordingFetcher

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "aapl_companyfacts.json"
APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")
TICKERS = {COMPANY_TICKERS_URL: {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}}


class _Oracle:
    """LLMPort fake that 'extracts' each claim from its gold metadata."""

    def __init__(self, claims: Sequence[LabelledClaim]) -> None:
        self._by_text = {lc.claim.text: lc.claim for lc in claims}

    def complete(
        self,
        messages: Sequence[Message],
        *,
        schema: type[BaseModel] | None = None,
        max_tokens: int = 1024,
        thinking: bool = True,
    ) -> LLMResult:
        c = self._by_text[re.sub(r"^<claim>|</claim>$", "", messages[-1].content)]
        assert c.period is not None and c.metric is not None and schema is not None
        amount = AMOUNT.search(c.text)
        reply = json.dumps(
            {
                "company": "Apple Inc.",
                "ticker": "AAPL",
                "metric": c.metric.value,
                "kind": "value" if c.asserted_value is not None else "direction",
                "fiscal_year": c.period.fiscal_year,
                "fiscal_period": c.period.fiscal_period.value,
                "amount_text": amount[0].strip() if amount else None,
                "direction": None if amount else ("up" if UP.search(c.text) else "down"),
            }
        )
        return LLMResult(text=reply, parsed=schema.model_validate_json(reply), model="oracle")


def test_reproduces_every_template_label_from_stored_facts(repo: PostgresFactRepository) -> None:
    repo.upsert(normalize_companyfacts(json.loads(FIXTURE.read_text())))
    as_of = date(2026, 11, 3)
    claims = build_test_set({APPLE: repo.get_facts(APPLE.cik)}, seed=1, per_company=15, as_of=as_of)
    assert {c.label for c in claims} == set(Label)

    resolver = SecCompanyResolver(RecordingFetcher(TICKERS))
    verifier = NumericVerifier(_Oracle(claims), resolver, repo, as_of=as_of)
    wrong = []
    for lc in claims:
        p = verifier.verify(blind(lc.claim))
        if p.label is not lc.label:
            wrong.append((lc.claim.text, lc.label.value, p.label.value, p.rationale))
        if p.label is not Label.NOT_ENOUGH_INFO:  # every verdict cites a stored fact
            stored = {(f.accession, f.value) for f in repo.get_facts(APPLE.cik)}
            assert {(c.accession, c.value) for c in p.citations} <= stored
    assert wrong == []


def test_factory_wires_filingcheck_to_postgres_without_network(dsn: str) -> None:
    settings = Settings(
        _env_file=None,  # hermetic: CI has no .env
        anthropic_api_key="sk-test",
        sec_user_agent="FilingCheck test test@example.com",
        database_url=dsn,
        facts_as_of=date(2026, 11, 3),
    )
    v = default_verifier_factory().create("filingcheck", settings)
    assert isinstance(v, NumericVerifier)
    assert v._as_of == date(2026, 11, 3)
    assert isinstance(v._facts, PostgresFactRepository)
