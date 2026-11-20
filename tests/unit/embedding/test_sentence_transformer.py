from collections.abc import Sequence

import numpy as np
import pytest

from filingcheck.adapters.embedding.sentence_transformer import SentenceTransformerEmbedder
from filingcheck.domain.errors import ExternalServiceError
from filingcheck.domain.ports import Embedder


class _Model:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[list[str], dict[str, object]]] = []
        self._fail = fail

    def encode(self, texts: Sequence[str], **kw: object) -> np.ndarray:
        self.calls.append((list(texts), kw))
        if self._fail:
            raise RuntimeError("MPS out of memory")
        return np.array([[float(len(t)), 0.0] for t in texts], dtype=np.float32)


def test_embeds_normalized_in_batches_and_is_an_embedder() -> None:
    model = _Model()
    emb = SentenceTransformerEmbedder(model=model, batch_size=4)
    assert isinstance(emb, Embedder)
    assert emb.embed(["ab", "abc"]) == [[2.0, 0.0], [3.0, 0.0]]
    ((_, kw),) = model.calls
    assert kw["normalize_embeddings"] is True and kw["batch_size"] == 4


def test_empty_input_skips_the_model() -> None:
    model = _Model()
    assert SentenceTransformerEmbedder(model=model).embed([]) == []
    assert model.calls == []


def test_model_errors_become_domain_errors() -> None:
    with pytest.raises(ExternalServiceError):
        SentenceTransformerEmbedder(model=_Model(fail=True)).embed(["x"])
