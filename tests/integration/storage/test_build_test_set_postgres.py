"""Test-set builder fed from facts stored in real Postgres."""

import json
from pathlib import Path

from filingcheck.adapters.sec.xbrl import normalize_companyfacts
from filingcheck.adapters.storage.postgres import PostgresFactRepository
from filingcheck.application.build_test_set import build_test_set
from filingcheck.domain.models import Company, Label

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "aapl_companyfacts.json"
APPLE = Company(cik="320193", ticker="AAPL", name="Apple Inc.")


def test_builds_all_three_labels_from_stored_facts_and_is_repeatable(
    repo: PostgresFactRepository,
) -> None:
    repo.upsert(normalize_companyfacts(json.loads(FIXTURE.read_text())))

    def build() -> list:
        return build_test_set({APPLE: repo.get_facts(APPLE.cik)}, seed=1, per_company=10)

    claims = build()
    assert {c.label for c in claims} == set(Label)
    assert claims == build()
    # every gold citation points at a fact that is really stored
    stored = {(f.accession, f.value) for f in repo.get_facts(APPLE.cik)}
    for c in claims:
        for cite in c.evidence:
            assert (cite.accession, cite.value) in stored
