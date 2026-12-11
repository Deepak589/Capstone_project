"""Adapter: `Reranker` on a local cross-encoder (bge-reranker-v2-m3, pairs with BGE-M3).

A cross-encoder reads query and passage together, so it catches what a single vector blurs
("Greater China" vs "Americas" in otherwise identical MD&A paragraphs). Slower than vector
search, so it only rescores the fused top candidates. Loads on first use.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

from filingcheck.domain.errors import ExternalServiceError

DEFAULT_RERANKER = "BAAI/bge-reranker-v2-m3"


class CrossEncoderReranker:
    def __init__(
        self,
        model_name: str = DEFAULT_RERANKER,
        *,
        batch_size: int = 16,
        max_length: int = 1024,
        local_files_only: bool = False,
        model: Any = None,
    ) -> None:
        self.model_name = model_name
        self._batch_size = batch_size
        self._max_length = max_length
        self._local_only = local_files_only
        self._model = model
        # one call at a time: fast tokenizers raise "Already borrowed" when shared across
        # threads, and the API verifies claims in parallel
        self._lock = threading.Lock()

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(
                self.model_name,
                max_length=self._max_length,
                local_files_only=self._local_only,
            )
        return self._model

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        try:
            with self._lock:
                scores = self._load().predict(
                    [(query, t) for t in texts],
                    batch_size=self._batch_size,
                    show_progress_bar=False,
                )
        except Exception as e:  # torch/HF raise many types; none may escape the adapter
            raise ExternalServiceError(f"reranking failed: {e}", service="reranker") from e
        return [float(s) for s in scores]
