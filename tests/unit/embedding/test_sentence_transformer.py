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


def test_concurrent_embed_calls_never_overlap_inside_the_model() -> None:
    """Fast tokenizers raise 'Already borrowed' under concurrent encode; the API runs
    claims on threads, so the adapter serialises calls."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    import numpy as np

    from filingcheck.adapters.embedding.sentence_transformer import SentenceTransformerEmbedder

    active, peak, lock = [0], [0], threading.Lock()

    class SlowModel:
        def encode(self, texts, **kw):  # type: ignore[no-untyped-def]
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            return np.ones((len(texts), 2))

    e = SentenceTransformerEmbedder(model=SlowModel())
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: e.embed(["x"]), range(8)))
    assert peak[0] == 1
