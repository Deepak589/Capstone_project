"""The embedding service must give the same vectors as the in-process model, or search
against the 150k stored chunk vectors silently degrades."""

import pytest
from fastapi.testclient import TestClient

from filingcheck.adapters.embedding.http import HttpEmbedder
from filingcheck.api.embed_service import create_embed_app
from tests.integration.embedding.test_bge_m3 import bge  # noqa: F401 - fixture

TEXTS = [
    "Apple depends on suppliers in Asia",
    "Net sales increased 2% compared with the prior year.",
]


def test_service_vectors_match_in_process_vectors(bge) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    with TestClient(create_embed_app(bge), base_url="http://embed") as client:
        remote = HttpEmbedder("http://embed", bge.model_name, client=client).embed(TEXTS)
    local = bge.embed(TEXTS)
    for r, loc in zip(remote, local, strict=True):
        assert sum(a * b for a, b in zip(r, loc, strict=True)) == pytest.approx(1.0, abs=1e-5)
