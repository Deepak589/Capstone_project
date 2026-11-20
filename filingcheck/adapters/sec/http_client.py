"""Adapter: HTTP GET of SEC JSON and filing documents. Translates httpx errors into domain errors
and refuses any host outside the SEC allow-list (least privilege)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import httpx

from filingcheck.adapters.sec.endpoints import ALLOWED_HOSTS
from filingcheck.domain.errors import ConfigurationError, SourceUnavailableError

JsonDict = dict[str, Any]


class SecHttpClient:
    def __init__(
        self,
        user_agent: str,
        *,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not user_agent.strip():
            raise ConfigurationError("SEC_USER_AGENT is not set (SEC requires name and email)")
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=timeout_s,
            transport=transport,
            follow_redirects=False,
        )

    def _get(self, url: str) -> httpx.Response:
        host = urlparse(url).hostname
        if host not in ALLOWED_HOSTS:
            raise ConfigurationError(f"{host!r} is not an allowed SEC host")
        try:
            resp = self._client.get(url)
        except httpx.HTTPError as e:
            raise SourceUnavailableError(
                f"request to {url} failed: {e}", service="sec", retryable=True
            ) from e
        if resp.status_code != 200:
            retryable = resp.status_code == 429 or resp.status_code >= 500
            raise SourceUnavailableError(
                f"SEC returned {resp.status_code} for {url}", service="sec", retryable=retryable
            )
        return resp

    def get_json(self, url: str) -> JsonDict:
        resp = self._get(url)
        try:
            data = resp.json()
        except json.JSONDecodeError as e:
            raise SourceUnavailableError(
                f"SEC response for {url} is not valid JSON", service="sec"
            ) from e
        if not isinstance(data, dict):
            raise SourceUnavailableError(f"unexpected JSON shape from {url}", service="sec")
        return data

    def get_text(self, url: str) -> str:
        return self._get(url).text

    def close(self) -> None:
        self._client.close()
