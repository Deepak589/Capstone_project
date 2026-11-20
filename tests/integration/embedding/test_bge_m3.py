import pytest

from filingcheck.adapters.embedding.sentence_transformer import SentenceTransformerEmbedder


@pytest.fixture(scope="module")
def bge() -> SentenceTransformerEmbedder:
    emb = SentenceTransformerEmbedder("BAAI/bge-m3", local_files_only=True)
    try:
        emb.embed(["warm up"])
    except Exception as e:  # noqa: BLE001 - model not in the local HF cache (e.g. CI)
        pytest.skip(f"BGE-M3 not cached locally: {e}")
    return emb


def test_bge_m3_ranks_the_matching_passage_first(bge: SentenceTransformerEmbedder) -> None:
    q, risk, rev = bge.embed(
        [
            "Apple depends on suppliers in Asia",
            "The Company relies on outsourcing partners located primarily in Asia.",
            "Net sales increased 2% compared with the prior year.",
        ]
    )
    assert len(q) == 1024

    def dot(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert dot(q, risk) > dot(q, rev)
    assert dot(q, q) == pytest.approx(1.0, abs=1e-3)
