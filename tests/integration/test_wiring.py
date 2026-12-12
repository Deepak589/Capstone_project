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


def _provider(llm: object) -> object:
    """Unwrap the decorator stack down to the provider adapter."""
    while hasattr(llm, "_inner"):
        llm = llm._inner
    return llm


def test_container_wires_real_anthropic_adapter_without_network() -> None:
    c = build_container(Settings(llm_provider="anthropic", anthropic_api_key="sk-test"))
    assert isinstance(_provider(c.llm), AnthropicLLM)


def test_plain_llm_baseline_wires_real_anthropic_adapter_without_network() -> None:
    from filingcheck.bootstrap import default_verifier_factory
    from filingcheck.eval.baselines import PlainLLMVerifier

    settings = Settings(llm_provider="anthropic", anthropic_api_key="sk-test")
    v = default_verifier_factory().create("plain_llm", settings)
    assert isinstance(v, PlainLLMVerifier)
    assert isinstance(_provider(v._llm), AnthropicLLM)


def test_claim_filter_wires_real_anthropic_adapter_without_network() -> None:
    from filingcheck.application.claim_filter import ClaimFilter
    from filingcheck.bootstrap import build_claim_filter

    f = build_claim_filter(Settings(llm_provider="anthropic", anthropic_api_key="sk-test"))
    assert isinstance(f, ClaimFilter)
    assert isinstance(_provider(f._llm), AnthropicLLM)
