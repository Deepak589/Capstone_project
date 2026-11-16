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
