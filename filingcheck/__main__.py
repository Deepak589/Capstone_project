"""CLI entry point: `python -m filingcheck ...`. Smoke tests run this."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import subprocess
import sys
from collections import Counter
from datetime import date
from importlib.metadata import version
from pathlib import Path

from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
from filingcheck.adapters.sec.endpoints import companyfacts_url, submissions_url
from filingcheck.adapters.sec.fact_source import SecFactSource
from filingcheck.application.build_test_set import build_test_set
from filingcheck.application.ingest import ingest, load_tickers
from filingcheck.application.paraphrase import PARAPHRASE_SYSTEM, paraphrase_claims
from filingcheck.bootstrap import (
    build_cache,
    build_llm,
    build_sec_fetcher,
    build_tracer,
    default_llm_factory,
    default_verifier_factory,
)
from filingcheck.config import Settings
from filingcheck.domain.errors import ConfigurationError
from filingcheck.domain.models import Company, Fact, LabelledClaim
from filingcheck.domain.ports import FactRepository, JsonFetcher, LLMPort, Verifier
from filingcheck.eval.runner import run_eval, save_result
from filingcheck.observability import configure_logging

DEFAULT_COMPANIES = Path("config/companies.txt")
RESULTS_DIR = Path("filingcheck/eval/results")


def _health(settings: Settings) -> dict[str, object]:
    """Config checks only. Never calls external APIs."""
    checks = {
        "sec_user_agent": bool(settings.sec_user_agent.strip()),
        "anthropic_api_key": bool(
            settings.anthropic_api_key and settings.anthropic_api_key.get_secret_value()
        ),
        "llm_provider_known": settings.llm_provider in default_llm_factory().names(),
    }
    optional = {  # off is allowed: no cache = full price, no tracing = no Langfuse traces
        "llm_cache": bool(settings.redis_url),
        "tracing": bool(settings.langfuse_public_key and settings.langfuse_secret_key),
    }
    return {
        "status": "ok" if all(checks.values()) else "degraded",
        "version": version("filingcheck"),
        "llm_provider": settings.llm_provider,
        "llm_providers": default_llm_factory().names(),
        "checks": checks,
        "optional": optional,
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
    claims = build_test_set(facts, seed=args.seed, per_company=args.limit, as_of=args.as_of)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        for c in claims:
            f.write(c.model_dump_json() + "\n")
    by_label = Counter(c.label.value for c in claims)
    by_kind = Counter(c.perturbation or "true" for c in claims)
    print(
        json.dumps(
            {
                "out": str(args.out),
                "seed": args.seed,
                "as_of": args.as_of.isoformat() if args.as_of else None,
                "companies": len(facts),
                "claims": len(claims),
                "by_label": dict(by_label),
                "by_perturbation": dict(by_kind),
            }
        )
    )
    return 0


def _git_hash() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return out + ("-dirty" if dirty else "")


def _eval(args: argparse.Namespace, settings: Settings, verifier: Verifier) -> int:
    raw = args.testset.read_bytes()
    claims = [LabelledClaim.model_validate_json(line) for line in raw.decode().splitlines() if line]
    if args.sample and args.sample < len(claims):
        claims = random.Random(args.seed).sample(claims, args.sample)
    cutoff = args.cutoff or settings.llm_training_cutoff
    result = run_eval(claims, verifier, cutoff=cutoff)
    result["config"] = {
        "verifier": verifier.name,
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "testset": str(args.testset),
        "testset_sha256": hashlib.sha256(raw).hexdigest(),
        "sample": args.sample,
        "seed": args.seed,
        "cutoff": cutoff.isoformat() if cutoff else None,
        "as_of": args.as_of.isoformat() if args.as_of else None,
        "git_hash": _git_hash(),
    }
    path = save_result(result, args.results_dir, args.name or verifier.name, today=date.today())
    summary = {k: v for k, v in result.items() if k != "predictions"}
    print(json.dumps({"result_file": str(path), **summary}, indent=2, default=str))
    return 0


def _paraphrase(args: argparse.Namespace, settings: Settings, llm: LLMPort) -> int:
    """Write the paraphrased set, a manifest (hashes, model, rejects) and a 10% hand-check CSV.
    Never overwrites: a paraphrase set is frozen once written, like the template set."""
    raw = args.testset.read_bytes()
    claims = [LabelledClaim.model_validate_json(line) for line in raw.decode().splitlines() if line]
    kept, rejected = paraphrase_claims(claims, llm, seed=args.seed)
    with args.out.open("x") as f:
        for c in kept:
            f.write(c.model_dump_json() + "\n")

    originals = {c.claim.id: c.claim.text for c in claims}
    sample = random.Random(args.seed).sample(kept, math.ceil(len(kept) / 10))
    with args.out.with_suffix(".handcheck.csv").open("x", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "label", "perturbation", "original", "paraphrase", "label_still_correct"])
        for c in sorted(sample, key=lambda c: c.claim.id):
            w.writerow(
                [
                    c.claim.id,
                    c.label.value,
                    c.perturbation or "true",
                    originals[c.claim.id],
                    c.claim.text,
                    "",
                ]
            )

    manifest = {
        "source": str(args.testset),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "out": str(args.out),
        "out_sha256": hashlib.sha256(args.out.read_bytes()).hexdigest(),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "prompt_sha256": hashlib.sha256(PARAPHRASE_SYSTEM.encode()).hexdigest(),
        "seed": args.seed,
        "git_hash": _git_hash(),
        "n_source": len(claims),
        "n_kept": len(kept),
        "kept_by_label": dict(Counter(c.label.value for c in kept)),
        "kept_by_perturbation": dict(Counter(c.perturbation or "true" for c in kept)),
        "rejected_by_reason": dict(Counter(r["reason"] for r in rejected)),
        "rejected": rejected,
    }
    args.out.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2))
    summary = {k: v for k, v in manifest.items() if k != "rejected"}
    print(json.dumps(summary, indent=2))
    return 0


def main(
    argv: list[str] | None = None,
    *,
    fetcher: JsonFetcher | None = None,
    repo: FactRepository | None = None,
    verifier: Verifier | None = None,
    llm: LLMPort | None = None,
) -> int:
    """`fetcher`, `repo`, `verifier` and `llm` are test injection points; the CLI leaves them
    unset."""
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
            p.add_argument(
                "--as-of",
                type=date.fromisoformat,
                default=None,
                help="YYYY-MM-DD; use only facts filed by then, so labels can't go stale",
            )
    ev = sub.add_parser("eval", help="run a verifier on a test set and save a result file")
    ev.add_argument("--testset", type=Path, required=True)
    ev.add_argument("--verifier", default="plain_llm", choices=default_verifier_factory().names())
    ev.add_argument("--sample", type=int, default=None, help="random claims to check (seeded)")
    ev.add_argument("--seed", type=int, default=42)
    ev.add_argument("--name", default=None, help="result file suffix; default is the verifier")
    ev.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    ev.add_argument(
        "--cutoff",
        type=date.fromisoformat,
        default=None,
        help="YYYY-MM-DD LLM training cutoff for the before/after split",
    )
    ev.add_argument(
        "--sonnet", action="store_true", help="use Claude Sonnet 5.5 instead of the default model"
    )
    ev.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
        help="YYYY-MM-DD; facts filed after this are invisible (required for filingcheck: use "
        "the test set's snapshot date)",
    )
    para = sub.add_parser("paraphrase", help="rewrite a test set in news style (paid LLM)")
    para.add_argument("--testset", type=Path, required=True)
    para.add_argument("--out", type=Path, required=True)
    para.add_argument("--seed", type=int, default=42)
    para.add_argument(
        "--sonnet", action="store_true", help="use Claude Sonnet 5.5 instead of the default model"
    )
    args = parser.parse_args(argv)

    settings = Settings()
    configure_logging(settings.log_level, settings.log_json)
    if args.command == "health":
        print(json.dumps(_health(settings), indent=2))
    elif args.command == "eval":
        if args.sonnet:
            settings = settings.model_copy(update={"llm_model": "claude-sonnet-5-5"})
        if args.verifier == "filingcheck" and args.as_of is None:
            parser.error("--as-of is required for --verifier filingcheck")
        settings = settings.model_copy(update={"facts_as_of": args.as_of})
        try:
            verifier = verifier or default_verifier_factory().create(args.verifier, settings)
        except ConfigurationError as e:
            parser.error(str(e))
        return _eval(args, settings, verifier)
    elif args.command == "paraphrase":
        if args.out.exists():
            parser.error(f"{args.out} exists; paraphrase sets are frozen, pick a new --out")
        if args.sonnet:
            settings = settings.model_copy(update={"llm_model": "claude-sonnet-5-5"})
        llm = llm or build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
        return _paraphrase(args, settings, llm)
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
        snap = f"_asof{args.as_of.isoformat()}" if args.as_of else ""
        args.out = args.out or Path(f"data/testsets/seed{args.seed}_limit{args.limit}{snap}.jsonl")
        return _build_testset(args, resolver, repo or _repo(settings))
    return 0


if __name__ == "__main__":
    sys.exit(main())
