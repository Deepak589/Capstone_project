import json
from pathlib import Path

import pytest

from filingcheck.adapters.sec.endpoints import companyfacts_url
from filingcheck.adapters.sec.fact_source import SecFactSource
from filingcheck.domain.errors import ConfigurationError
from filingcheck.domain.models import Metric
from filingcheck.domain.ports import FactSource
from tests.fakes import RecordingFetcher

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sec" / "aapl_companyfacts.json"
URL = companyfacts_url("320193")


@pytest.fixture
def fetcher() -> RecordingFetcher:
    return RecordingFetcher({URL: json.loads(FIXTURE.read_text())})


def test_implements_port(fetcher: RecordingFetcher) -> None:
    assert isinstance(SecFactSource(fetcher), FactSource)


def test_get_facts_fetches_companyfacts_url_and_pads_cik(fetcher: RecordingFetcher) -> None:
    facts = SecFactSource(fetcher).get_facts("320193")
    assert fetcher.urls == [URL]
    assert facts and {f.cik for f in facts} == {"0000320193"}


def test_metric_filter(fetcher: RecordingFetcher) -> None:
    facts = SecFactSource(fetcher).get_facts("320193", Metric.NET_INCOME)
    assert facts and {f.metric for f in facts} == {Metric.NET_INCOME}


def test_bad_cik_raises_before_any_fetch(fetcher: RecordingFetcher) -> None:
    with pytest.raises(ConfigurationError):
        SecFactSource(fetcher).get_facts("abc")
    assert fetcher.urls == []
