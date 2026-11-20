import pytest

from filingcheck.config import llm_price_per_mtok
from filingcheck.domain.errors import ConfigurationError


def test_known_models_have_a_price() -> None:
    assert llm_price_per_mtok("claude-haiku-5-5") == (0.10, 0.50)
    assert llm_price_per_mtok("claude-sonnet-5-5") == (2.0, 10.0)


def test_unknown_model_fails_closed() -> None:
    # no price means the spend cap cannot work, so refuse instead of running uncapped
    with pytest.raises(ConfigurationError):
        llm_price_per_mtok("claude-mystery")


def test_default_retrieval_is_hybrid_plus_hyde_without_the_reranker() -> None:
    # 17 Nov pilot eval: HyDE raised Recall@8, the reranker lowered it (cause not yet found)
    from filingcheck.config import Settings

    s = Settings(_env_file=None)
    assert s.hyde is True and s.rerank_model is None
