"""CLI entry point: `python -m filingcheck ...`. Smoke tests run this."""

from __future__ import annotations

import argparse
import json
import sys
from importlib.metadata import version

from filingcheck.adapters.sec.endpoints import companyfacts_url, submissions_url
from filingcheck.bootstrap import default_llm_factory
from filingcheck.config import Settings
from filingcheck.domain.errors import ConfigurationError
from filingcheck.observability import configure_logging


def _health(settings: Settings) -> dict[str, object]:
    """Config checks only. Never calls external APIs."""
    checks = {
        "sec_user_agent": bool(settings.sec_user_agent.strip()),
        "anthropic_api_key": bool(
            settings.anthropic_api_key and settings.anthropic_api_key.get_secret_value()
        ),
        "llm_provider_known": settings.llm_provider in default_llm_factory().names(),
    }
    return {
        "status": "ok" if all(checks.values()) else "degraded",
        "version": version("filingcheck"),
        "llm_provider": settings.llm_provider,
        "llm_providers": default_llm_factory().names(),
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="filingcheck")
    parser.add_argument(
        "--version", action="version", version=f"filingcheck {version('filingcheck')}"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health", help="check configuration (no external calls)")
    urls = sub.add_parser("sec-urls", help="print SEC endpoint URLs for a CIK (no network)")
    urls.add_argument("--cik", required=True)
    args = parser.parse_args(argv)

    settings = Settings()
    configure_logging(settings.log_level, settings.log_json)
    if args.command == "health":
        print(json.dumps(_health(settings), indent=2))
    elif args.command == "sec-urls":
        try:
            out = {
                "submissions": submissions_url(args.cik),
                "companyfacts": companyfacts_url(args.cik),
            }
        except ConfigurationError as e:
            parser.error(str(e))
        print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
