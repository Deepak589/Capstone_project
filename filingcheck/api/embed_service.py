"""BGE-M3 embedding service: holds the model so API replicas don't each load ~2 GB.

Run: uvicorn filingcheck.api.embed_service:app --port 8001, then set EMBED_URL on the API.
Internal only: no auth, so never expose it outside the private network (cluster/compose).
It uses the same `SentenceTransformerEmbedder` as the in-process path, so vectors match the
stored chunks. The model loads at startup, so /v1/health answers only once it is ready.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import anyio
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from filingcheck.domain.errors import FilingCheckError
from filingcheck.domain.ports import Embedder

MAX_TEXTS = 256  # per request; HttpEmbedder sends 64
MAX_CHARS = 20_000  # per text; the model truncates at 1,024 tokens anyway


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_TEXTS)


class EmbedResponse(BaseModel):
    model: str
    vectors: list[list[float]]


def create_embed_app(embedder: Embedder, *, warm: bool = False) -> FastAPI:
    model = str(getattr(embedder, "model_name", type(embedder).__name__))

    @asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        if warm:
            await anyio.to_thread.run_sync(embedder.embed, ["warm-up"])
        yield

    app = FastAPI(title="FilingCheck embedding service", lifespan=lifespan)

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "model": model}

    # sync endpoint: FastAPI runs it in a worker thread; the embedder serialises model calls
    @app.post("/v1/embed")
    def embed(req: EmbedRequest) -> EmbedResponse:
        if any(len(t) > MAX_CHARS for t in req.texts):
            raise HTTPException(422, f"each text must be at most {MAX_CHARS} characters")
        try:
            vectors = embedder.embed(req.texts)
        except FilingCheckError as e:
            raise HTTPException(503, f"embedding failed: {type(e).__name__}") from e
        return EmbedResponse(model=model, vectors=vectors)

    return app


def _default_app() -> Any:
    from filingcheck.adapters.embedding.sentence_transformer import SentenceTransformerEmbedder
    from filingcheck.config import get_settings

    return create_embed_app(SentenceTransformerEmbedder(get_settings().embed_model), warm=True)


app = _default_app()
