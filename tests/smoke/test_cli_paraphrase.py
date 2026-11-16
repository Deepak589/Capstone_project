"""`filingcheck paraphrase` through the real CLI entry point, with a fake LLM (no paid API)."""

import csv
import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from filingcheck.__main__ import main
from filingcheck.domain.models import (
    Claim,
    ClaimType,
    FiscalPeriod,
    Label,
    LabelledClaim,
    Metric,
    Period,
)
from tests.fakes import QueuedLLM


def _claim(i: int) -> LabelledClaim:
    return LabelledClaim(
        claim=Claim(
            id=f"BA-{i}",
            text="BOEING CO reported cash and cash equivalents of $10.9 billion in Q2 fiscal 2024.",
            claim_type=ClaimType.NUMERIC,
            company="BA",
            metric=Metric.CASH,
            period=Period(fiscal_year=2024, fiscal_period=FiscalPeriod.Q2, end=date(2024, 6, 30)),
            asserted_value=Decimal("10.9e9"),
        ),
        label=Label.SUPPORTED,
    )


def test_paraphrase_writes_set_manifest_and_handcheck(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "ts.jsonl"
    src.write_text("".join(_claim(i).model_dump_json() + "\n" for i in range(20)))
    good = '{"text": "Boeing held $10.9bn in cash and cash equivalents in Q2 fiscal 2024."}'
    llm = QueuedLLM([good] * 19 + ['{"text": "Boeing held about $11bn in cash in fiscal 2024."}'])
    out = tmp_path / "para.jsonl"

    assert main(["paraphrase", "--testset", str(src), "--out", str(out)], llm=llm) == 0

    kept = [LabelledClaim.model_validate_json(x) for x in out.read_text().splitlines()]
    assert len(kept) == 19 and kept[0].claim.text.startswith("Boeing held")
    manifest = json.loads(out.with_suffix(".manifest.json").read_text())
    assert manifest["n_source"] == 20 and manifest["n_kept"] == 19
    assert manifest["source_sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert manifest["out_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert manifest["rejected_by_reason"] == {"period_changed": 1}
    with out.with_suffix(".handcheck.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2  # 10% of kept, rounded up
    assert rows[0]["original"].startswith("BOEING CO") and rows[0]["label_still_correct"] == ""
    assert json.loads(capsys.readouterr().out)["n_kept"] == 19


def test_paraphrase_refuses_to_overwrite(tmp_path: Path) -> None:
    src = tmp_path / "ts.jsonl"
    src.write_text(_claim(0).model_dump_json() + "\n")
    out = tmp_path / "para.jsonl"
    out.write_text("frozen\n")
    with pytest.raises(SystemExit):
        main(["paraphrase", "--testset", str(src), "--out", str(out)], llm=QueuedLLM([]))
    assert out.read_text() == "frozen\n"
