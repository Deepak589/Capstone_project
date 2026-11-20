import pytest

from filingcheck.adapters.embedding.cross_encoder import CrossEncoderReranker


@pytest.fixture(scope="module")
def reranker() -> CrossEncoderReranker:
    rr = CrossEncoderReranker(local_files_only=True)
    try:
        rr.score("warm", ["up"])
    except Exception as e:  # noqa: BLE001 - model not in the local HF cache (e.g. CI)
        pytest.skip(f"bge-reranker-v2-m3 not cached locally: {e}")
    return rr


def test_reranker_separates_near_identical_region_paragraphs(
    reranker: CrossEncoderReranker,
) -> None:
    # the case dense search got wrong on real Apple MD&A text
    china, americas = reranker.score(
        "Apple net sales decreased in Greater China",
        [
            "Greater China net sales decreased during 2025 compared to 2024 due primarily to "
            "lower net sales of iPhone.",
            "Americas net sales increased during 2025 compared to 2024 due primarily to higher "
            "net sales of iPhone.",
        ],
    )
    assert china > americas
