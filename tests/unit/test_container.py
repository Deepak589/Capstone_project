from filingcheck.bootstrap import ProviderFactory, build_container
from filingcheck.config import Settings
from filingcheck.domain.ports import LLMPort, Tracer
from tests.fakes import FakeLLM


def test_container_builds_from_settings_with_injected_factory() -> None:
    llms: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    llms.register("fake", lambda s: FakeLLM())
    c = build_container(Settings(llm_provider="fake"), llm_factory=llms)
    assert isinstance(c.llm, FakeLLM)
    assert isinstance(c.tracer, Tracer)
