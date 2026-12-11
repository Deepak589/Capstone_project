"""Adapter: `Embedder` on a local sentence-transformers model (BGE-M3 dense by default).

Runs locally (no API cost, filing text never leaves the machine). Vectors are L2-normalised,
so cosine similarity = inner product in pgvector. The model loads on first use: importing
this module or building the container stays fast.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

from filingcheck.domain.errors import ExternalServiceError

DEFAULT_MODEL = "BAAI/bge-m3"
DIM = 1024
_MAX_SEQ_TOKENS = 1024  # chunks are <= 2,000 chars (~500 tokens); caps memory on long input


class SentenceTransformerEmbedder:
    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        *,
        batch_size: int = 16,
        local_files_only: bool = False,
        model: Any = None,
    ) -> None:
        self.model_name = model_name
        self._batch_size = batch_size
        self._local_only = local_files_only
        self._model = model
        # one call at a time: fast tokenizers raise "Already borrowed" when shared across
        # threads, and the API verifies claims in parallel
        self._lock = threading.Lock()

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, local_files_only=self._local_only)
            self._model.max_seq_length = _MAX_SEQ_TOKENS
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            with self._lock:
                vectors = self._load().encode(
                    list(texts),
                    batch_size=self._batch_size,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                )
        except Exception as e:  # torch/HF raise many types; none may escape the adapter
            raise ExternalServiceError(f"embedding failed: {e}", service="embedder") from e
        return [[float(x) for x in row] for row in vectors]
