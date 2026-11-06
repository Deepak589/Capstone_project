import json
import os
import subprocess
import sys


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "filingcheck", *args],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, **(env or {})},
    )


def test_version() -> None:
    out = _run("--version")
    assert out.returncode == 0
    assert out.stdout.strip().startswith("filingcheck ")


def test_health_reports_config_without_calling_apis() -> None:
    out = _run("health", env={"ANTHROPIC_API_KEY": "", "SEC_USER_AGENT": ""})
    assert out.returncode == 0, out.stderr
    report = json.loads(out.stdout)
    assert report["status"] in {"ok", "degraded"}
    assert "anthropic" in report["llm_providers"]
    assert report["checks"]["sec_user_agent"] is False
    assert set(report["optional"]) == {"llm_cache", "tracing"}


def test_sec_urls_command() -> None:
    out = _run("sec-urls", "--cik", "320193")
    assert out.returncode == 0, out.stderr
    urls = json.loads(out.stdout)
    assert urls["companyfacts"].endswith("CIK0000320193.json")


def test_sec_urls_rejects_bad_cik() -> None:
    out = _run("sec-urls", "--cik", "abc")
    assert out.returncode == 2
    assert "invalid CIK" in out.stderr
