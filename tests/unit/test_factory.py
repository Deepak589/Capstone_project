import pytest

from filingcheck.bootstrap import ProviderFactory, default_llm_factory
from filingcheck.config import Settings
from filingcheck.domain.errors import ConfigurationError
from filingcheck.domain.ports import LLMPort
from tests.fakes import FakeLLM


def test_registered_builder_is_used() -> None:
    factory: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    factory.register("fake", lambda s: FakeLLM())
    assert isinstance(factory.create("fake", Settings()), FakeLLM)


def test_factories_do_not_share_registrations() -> None:
    a: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    a.register("fake", lambda s: FakeLLM())
    b: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    assert a.names() == ["fake"]
    assert b.names() == []


def test_unknown_name_raises_configuration_error_listing_known() -> None:
    factory: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    factory.register("fake", lambda s: FakeLLM())
    with pytest.raises(ConfigurationError, match="known: fake"):
        factory.create("nope", Settings())


def test_duplicate_registration_rejected() -> None:
    factory: ProviderFactory[LLMPort] = ProviderFactory("LLM provider")
    factory.register("fake", lambda s: FakeLLM())
    with pytest.raises(ConfigurationError, match="already registered"):
        factory.register("fake", lambda s: FakeLLM())


def test_default_factory_has_anthropic_and_needs_key() -> None:
    factory = default_llm_factory()
    assert "anthropic" in factory.names()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        factory.create("anthropic", Settings(anthropic_api_key=None))


def test_default_verifier_factory_has_plain_llm_and_needs_key() -> None:
    from filingcheck.bootstrap import default_verifier_factory

    factory = default_verifier_factory()
    assert "plain_llm" in factory.names()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        factory.create("plain_llm", Settings(anthropic_api_key=None))


def test_default_verifier_factory_has_filingcheck_and_needs_key() -> None:
    from filingcheck.bootstrap import default_verifier_factory

    factory = default_verifier_factory()
    assert "filingcheck" in factory.names()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        factory.create("filingcheck", Settings(anthropic_api_key=None))


def test_default_verifier_factory_has_plain_rag_and_needs_key() -> None:
    from filingcheck.bootstrap import default_verifier_factory

    factory = default_verifier_factory()
    assert "plain_rag" in factory.names()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        factory.create("plain_rag", Settings(anthropic_api_key=None))


def test_default_verifier_factory_has_the_agent_and_needs_key() -> None:
    from filingcheck.bootstrap import default_verifier_factory

    factory = default_verifier_factory()
    assert "filingcheck_agent" in factory.names()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        factory.create("filingcheck_agent", Settings(anthropic_api_key=None))


def test_default_verifier_factory_has_crag_and_needs_key() -> None:
    from filingcheck.bootstrap import default_verifier_factory

    factory = default_verifier_factory()
    assert "filingcheck_crag" in factory.names()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        factory.create("filingcheck_crag", Settings(anthropic_api_key=None))


def test_with_hyde_wraps_only_when_the_setting_is_on() -> None:
    from filingcheck.bootstrap import with_hyde
    from filingcheck.retrieval.search.hyde import HydeRetriever

    class _R:
        def search(self, query, filt, k=8):  # type: ignore[no-untyped-def]
            return []

    inner = _R()
    assert isinstance(with_hyde(inner, Settings(hyde=True), FakeLLM()), HydeRetriever)
    assert with_hyde(inner, Settings(hyde=False), FakeLLM()) is inner


def test_build_embedder_returns_one_shared_model_per_name() -> None:
    from filingcheck.bootstrap import build_embedder

    s = Settings()
    assert build_embedder(s) is build_embedder(s)


def test_build_embedder_calls_the_embedding_service_when_embed_url_is_set() -> None:
    from filingcheck.adapters.embedding.http import HttpEmbedder
    from filingcheck.bootstrap import build_embedder

    e = build_embedder(Settings(embed_url="http://embed:8001"))
    assert isinstance(e, HttpEmbedder) and e.model_name == "BAAI/bge-m3"
    assert build_embedder(Settings(embed_url="http://embed:8001")) is e
