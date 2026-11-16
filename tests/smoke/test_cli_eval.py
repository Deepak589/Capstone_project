"""`filingcheck eval` through the real CLI entry point, with a fake verifier (no paid API)."""

import json
from pathlib import Path

import pytest

from filingcheck.__main__ import main
from filingcheck.domain.models import Claim, ClaimType, Label, LabelledClaim, Prediction


class _Echo:
    name = "echo"

    def verify(self, claim: Claim) -> Prediction:
        return Prediction(claim_id=claim.id, label=Label.SUPPORTED, confidence=1.0)


def _testset(tmp_path: Path) -> Path:
    path = tmp_path / "ts.jsonl"
    rows = [
        LabelledClaim(
            claim=Claim(id=f"c{i}", text=f"claim {i}", claim_type=ClaimType.NUMERIC),
            label=label,
            perturbation=None if label is Label.SUPPORTED else "number",
        )
        for i, label in enumerate([Label.SUPPORTED, Label.REFUTED, Label.REFUTED])
    ]
    path.write_text("".join(r.model_dump_json() + "\n" for r in rows))
    return path


def test_eval_writes_a_result_file_with_config_and_git_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    results = tmp_path / "results"
    args = ["eval", "--testset", str(_testset(tmp_path)), "--results-dir", str(results)]
    assert main(args, verifier=_Echo()) == 0

    summary = json.loads(capsys.readouterr().out)
    (path,) = results.iterdir()
    assert summary["result_file"] == str(path)
    saved = json.loads(path.read_text())
    assert saved["config"]["verifier"] == "echo"
    assert saved["config"]["testset_sha256"]
    assert "git_hash" in saved["config"]
    assert saved["false_supported_rate"]["value"] == 1.0
    assert len(saved["predictions"]) == 3


def test_eval_sample_is_seeded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ts = _testset(tmp_path)
    ids = []
    for _ in range(2):
        args = ["eval", "--testset", str(ts), "--sample", "2", "--results-dir", str(tmp_path / "r")]
        assert main(args, verifier=_Echo()) == 0
        capsys.readouterr()
    for p in sorted((tmp_path / "r").iterdir()):
        ids.append([x["claim_id"] for x in json.loads(p.read_text())["predictions"]])
    assert len(ids[0]) == 2 and ids[0] == ids[1]


def test_eval_without_api_key_exits_with_a_clear_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with pytest.raises(SystemExit) as exc:
        main(["eval", "--testset", str(_testset(tmp_path)), "--results-dir", str(tmp_path)])
    assert exc.value.code == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flags", "model"), [([], "claude-haiku-5-5"), (["--sonnet"], "claude-sonnet-5-5")]
)
def test_eval_defaults_to_haiku_and_sonnet_flag_switches_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    model: str,
) -> None:
    monkeypatch.delenv("LLM_MODEL", raising=False)
    results = tmp_path / "results"
    args = ["eval", "--testset", str(_testset(tmp_path)), "--results-dir", str(results), *flags]
    assert main(args, verifier=_Echo()) == 0
    capsys.readouterr()
    (path,) = results.iterdir()
    assert json.loads(path.read_text())["config"]["llm_model"] == model


def test_filingcheck_eval_requires_as_of_and_records_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ts, results = _testset(tmp_path), tmp_path / "results"
    base = ["eval", "--testset", str(ts), "--verifier", "filingcheck"]
    with pytest.raises(SystemExit):
        main([*base, "--results-dir", str(results)], verifier=_Echo())
    args = [*base, "--as-of", "2026-11-03", "--results-dir", str(results)]
    assert main(args, verifier=_Echo()) == 0
    (path,) = results.iterdir()
    assert json.loads(path.read_text())["config"]["as_of"] == "2026-11-03"
