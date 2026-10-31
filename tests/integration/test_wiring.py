from pathlib import Path

from filingcheck.adapters.llm.anthropic import AnthropicLLM
from filingcheck.bootstrap import build_container
from filingcheck.config import Settings


def test_settings_load_from_env_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("LLM_MODEL=test-model\nSEC_MAX_RPS=5\n")
    s = Settings(_env_file=env)  # type: ignore[call-arg]
    assert s.llm_model == "test-model"
    assert s.sec_max_rps == 5


def test_container_wires_real_anthropic_adapter_without_network() -> None:
    c = build_container(Settings(llm_provider="anthropic", anthropic_api_key="sk-test"))
    assert isinstance(c.llm, AnthropicLLM)
