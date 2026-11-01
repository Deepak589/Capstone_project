"""CLI entry point: `python -m filingcheck ...`. Smoke tests run this."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
from filingcheck.adapters.sec.endpoints import companyfacts_url, submissions_url
from filingcheck.adapters.sec.fact_source import SecFactSource
from filingcheck.application.build_test_set import build_test_set
from filingcheck.application.ingest import ingest, load_tickers
from filingcheck.bootstrap import build_sec_fetcher, default_llm_factory
from filingcheck.config import Settings
from filingcheck.domain.errors import ConfigurationError
from filingcheck.domain.models import Company, Fact
from filingcheck.domain.ports import FactRepository, JsonFetcher
from filingcheck.observability import configure_logging

DEFAULT_COMPANIES = Path("config/companies.txt")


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


def _tickers(args: argparse.Namespace) -> list[str]:
    if args.tickers:
        return [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    return load_tickers(args.companies_file)


def _repo(settings: Settings) -> FactRepository:
    from filingcheck.adapters.storage.postgres import PostgresFactRepository

    repo = PostgresFactRepository(settings.database_url)
    repo.create_schema()
    return repo


def _build_testset(
    args: argparse.Namespace, resolver: SecCompanyResolver, repo: FactRepository
) -> int:
    facts: dict[Company, list[Fact]] = {}
    for ticker in _tickers(args):
        company = resolver.resolve(ticker)
        stored = repo.get_facts(company.cik) if company else []
        if company and stored:
            facts[company] = stored
    claims = build_test_set(facts, seed=args.seed, per_company=args.limit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        for c in claims:
            f.write(c.model_dump_json() + "\n")
    by_label = Counter(c.label.value for c in claims)
    print(
        json.dumps(
            {
                "out": str(args.out),
                "seed": args.seed,
                "companies": len(facts),
                "claims": len(claims),
                "by_label": dict(by_label),
            }
        )
    )
    return 0


def main(
    argv: list[str] | None = None,
    *,
    fetcher: JsonFetcher | None = None,
    repo: FactRepository | None = None,
) -> int:
    """`fetcher` and `repo` are injection points for tests; the CLI leaves them unset."""
    parser = argparse.ArgumentParser(prog="filingcheck")
    parser.add_argument(
        "--version", action="version", version=f"filingcheck {version('filingcheck')}"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health", help="check configuration (no external calls)")
    urls = sub.add_parser("sec-urls", help="print SEC endpoint URLs for a CIK (no network)")
    urls.add_argument("--cik", required=True)
    for name, helptext in (
        ("ingest", "fetch SEC facts for tickers and store them"),
        ("build-testset", "build labelled claims from stored facts"),
    ):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--tickers", help="comma-separated; default is the companies file")
        p.add_argument("--companies-file", type=Path, default=DEFAULT_COMPANIES)
        if name == "ingest":
            p.add_argument("--dry-run", action="store_true", help="fetch and count, store nothing")
        else:
            p.add_argument("--limit", type=int, default=10, help="facts sampled per company")
            p.add_argument("--seed", type=int, default=42)
            p.add_argument("--out", type=Path, default=None)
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
    else:
        fetcher = fetcher or build_sec_fetcher(settings)
        resolver = SecCompanyResolver(fetcher)
        if args.command == "ingest":
            if not args.dry_run:
                repo = repo or _repo(settings)
            results = ingest(
                _tickers(args),
                resolver,
                SecFactSource(fetcher),
                None if args.dry_run else repo,
            )
            print(json.dumps([r.__dict__ for r in results], indent=2))
            return 1 if any(r.error for r in results) else 0
        args.out = args.out or Path(f"data/testsets/seed{args.seed}_limit{args.limit}.jsonl")
        return _build_testset(args, resolver, repo or _repo(settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
