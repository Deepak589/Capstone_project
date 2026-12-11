"""Adapter: `Embedder` that calls the BGE-M3 embedding service (`filingcheck.api.embed_service`).

Lets API replicas stay small: the ~2 GB model lives in the service, not in every API process.
The reply names the model that made the vectors; a mismatch is refused, because vectors from
another model would silently wreck search against the stored chunk vectors. httpx errors
become `ExternalServiceError` (retryable for network faults and 5xx).
"""

from __future__ import annotations

from collections.abc import Sequence

import httpx

from filingcheck.domain.errors import ExternalServiceError


class HttpEmbedder:
    def __init__(
        self,
        base_url: str,
        model_name: str,
        *,
        batch_size: int = 64,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.model_name = model_name  # chunk_store records this per stored chunk
        self._url = base_url.rstrip("/") + "/v1/embed"
        self._batch = batch_size
        self._client = client or httpx.Client(timeout=timeout_s, transport=transport)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._batch):
            out.extend(self._post(list(texts[i : i + self._batch])))
        return out

    def _post(self, texts: list[str]) -> list[list[float]]:
        try:
            resp = self._client.post(self._url, json={"texts": texts})
        except httpx.HTTPError as e:
            raise _error(f"embedding service unreachable: {e}", retryable=True) from e
        if resp.status_code != 200:
            raise _error(
                f"embedding service returned {resp.status_code}",
                retryable=resp.status_code == 429 or resp.status_code >= 500,
            )
        try:
            body = resp.json()
            model, vectors = body["model"], body["vectors"]
        except (ValueError, KeyError, TypeError) as e:
            raise _error("embedding service sent an unexpected reply") from e
        if model != self.model_name:
            raise _error(f"embedding service runs {model}, expected {self.model_name}")
        if len(vectors) != len(texts):
            raise _error(f"embedding service returned {len(vectors)} vectors for {len(texts)}")
        return [[float(x) for x in v] for v in vectors]


def _error(message: str, *, retryable: bool = False) -> ExternalServiceError:
    return ExternalServiceError(message, service="embedder", retryable=retryable)
