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
from collections.abc import Callable
from datetime import date
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import Any

from filingcheck.adapters.sec.company_resolver import SecCompanyResolver
from filingcheck.adapters.sec.decorators import read_cached_text
from filingcheck.adapters.sec.endpoints import companyfacts_url, submissions_url
from filingcheck.adapters.sec.fact_source import SecFactSource
from filingcheck.adapters.sec.filings import SecFilingSource
from filingcheck.application.build_goldset import (
    GOLD_SYSTEM,
    gold_base_id,
    make_gold_claims,
    pick_numeric,
    validate_gold,
)
from filingcheck.application.build_test_set import build_test_set
from filingcheck.application.ingest import ingest, load_tickers
from filingcheck.application.ingest_text import ingest_text
from filingcheck.application.paraphrase import PARAPHRASE_SYSTEM, paraphrase_claims
from filingcheck.bootstrap import (
    build_cache,
    build_chunk_store,
    build_embedder,
    build_llm,
    build_retriever,
    build_sec_fetcher,
    build_tracer,
    default_llm_factory,
    default_verifier_factory,
    with_hyde,
)
from filingcheck.config import Settings, llm_price_per_mtok
from filingcheck.domain.errors import BudgetExceededError, ConfigurationError
from filingcheck.domain.models import Citation, CitationKind, Company, Fact, LabelledClaim
from filingcheck.domain.ports import (
    ChunkRepository,
    Embedder,
    FactRepository,
    LLMPort,
    Retriever,
    SecFetcher,
    Verifier,
)
from filingcheck.domain.retrieval import Section
from filingcheck.eval.retrieval import run_retrieval_eval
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


def _sectors(path: Path) -> dict[str, str]:
    """Ticker -> the `# sector` comment line above it in the companies file."""
    out, current = {}, ""
    for line in path.read_text().splitlines():
        if line.strip().startswith("#"):
            current = line.strip().lstrip("#").strip()
        elif t := line.split("#", 1)[0].strip().upper():
            out[t] = current
    return out


def _xbrl_text(ev: Citation) -> str:
    p = ev.period
    when = f"{p.fiscal_period.value} {p.fiscal_year} ending {p.end}" if p else ""
    return f"XBRL {ev.concept} = {ev.value} ({when}, accession {ev.accession})"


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
    try:
        result = run_eval(
            claims,
            verifier,
            cutoff=cutoff,
            price_per_mtok=llm_price_per_mtok(settings.llm_model),
            max_usd=args.max_usd,
        )
    except BudgetExceededError as e:
        # no result file: a partial run would be scored as if it were the whole set
        print(f"eval stopped: {e}", file=sys.stderr)
        return 2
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
        "max_usd": args.max_usd,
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


GOLD_SECTIONS = (Section.RISK_FACTORS, Section.MDNA, Section.BUSINESS)


def _build_goldset(
    args: argparse.Namespace,
    settings: Settings,
    resolver: SecCompanyResolver,
    sampler: Any,
    llm: LLMPort,
    repo: FactRepository | None,
) -> int:
    """Claims from sampled filing passages (plus XBRL rows with --with-numeric) + manifest + a
    hand-check CSV of every row. Every row is checked against the stores before anything is
    written. Frozen once written, and unsigned until a human fills `label_correct`."""
    companies = {}
    for t in _tickers(args):
        company = resolver.resolve(t)
        if company is None:
            print(f"unknown ticker {t}", file=sys.stderr)
            return 1
        companies[company.cik] = company
    passages = sampler.sample_passages(
        list(companies), per_company=args.per_company, seed=args.seed, sections=GOLD_SECTIONS,
        min_chars=400, as_of=args.as_of,
    )  # fmt: skip
    excluded = {
        LabelledClaim.model_validate_json(line).claim.id[:-2]
        for path in args.exclude
        for line in path.read_text().splitlines()
        if line
    }
    n_sampled = len(passages)
    passages = [p for p in passages if gold_base_id(p.id) not in excluded]
    kept, rejected = make_gold_claims([(p, companies[p.metadata.cik]) for p in passages], llm)
    facts = {cik: repo.get_facts(cik) for cik in companies} if repo is not None else {}
    if args.with_numeric:
        made = build_test_set(
            {co: facts[cik] for cik, co in companies.items() if facts[cik]},
            seed=args.seed, per_company=3, as_of=args.as_of,
        )  # fmt: skip
        kept += pick_numeric(made, seed=args.seed)
    by_ticker = {co.ticker or co.cik: co for co in companies.values()}
    problems = validate_gold(kept, by_ticker, facts, sampler)
    if problems:
        print("validation failed, nothing written:\n" + "\n".join(problems), file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as f:
        for c in kept:
            f.write(c.model_dump_json() + "\n")
    with args.out.with_suffix(".handcheck.csv").open("x", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "company", "period", "form_section", "label", "claim", "evidence_quote",
                    "label_correct", "notes"])  # fmt: skip
        for c in kept:
            ev, p = c.evidence[0], c.claim.period
            period = f"{p.fiscal_period.value} {p.fiscal_year}" if p else ""
            if ev.kind is CitationKind.XBRL:
                section, quote = "xbrl", "; ".join(_xbrl_text(e) for e in c.evidence)
            else:
                section, quote = ev.section or "", ev.text_span or ""
            w.writerow([c.claim.id, c.claim.company, period, section, c.label.value,
                        c.claim.text, quote, "", ""])  # fmt: skip
    sector = _sectors(args.companies_file)
    manifest = {
        "status": "unsigned golden candidate set",
        "out": str(args.out),
        "out_sha256": hashlib.sha256(args.out.read_bytes()).hexdigest(),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "prompt_sha256": hashlib.sha256(GOLD_SYSTEM.encode()).hexdigest(),
        "seed": args.seed,
        "per_company": args.per_company,
        "as_of": args.as_of.isoformat(),
        "sections": [s.value for s in GOLD_SECTIONS],
        "tickers": [co.ticker for co in companies.values()],
        "excluded_sets": [str(p) for p in args.exclude],
        "git_hash": _git_hash(),
        "n_passages": len(passages),
        "n_excluded_passages": n_sampled - len(passages),
        "n_claims": len(kept),
        "kept_by_section": dict(Counter(c.evidence[0].section or "xbrl" for c in kept)),
        "kept_by_type_label": dict(
            Counter(f"{c.claim.claim_type.value}|{c.label.value}" for c in kept)
        ),
        "kept_by_perturbation": dict(Counter(c.perturbation or "true" for c in kept)),
        "balance": dict(
            Counter(
                f"{c.claim.company}|{sector.get(c.claim.company or '', '')}|"
                f"{c.claim.claim_type.value}|{c.label.value}"
                for c in kept
            )
        ),
        "validation_problems": problems,
        "rejected_by_reason": dict(Counter(r["reason"] for r in rejected)),
        "rejected": rejected,
    }
    args.out.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps({k: v for k, v in manifest.items() if k not in ("rejected", "balance")},
                     indent=2))  # fmt: skip
    return 0


def _eval_retrieval(
    args: argparse.Namespace,
    settings: Settings,
    resolver: SecCompanyResolver,
    retriever: Retriever,
) -> int:
    raw = args.goldset.read_bytes()
    gold = [LabelledClaim.model_validate_json(line) for line in raw.decode().splitlines() if line]
    result: dict[str, Any] = {
        "config": {
            "goldset": str(args.goldset),
            "goldset_sha256": hashlib.sha256(raw).hexdigest(),
            "k": args.k,
            "as_of": args.as_of.isoformat(),
            "embed_model": settings.embed_model,
            "rerank_model": None if args.no_rerank else settings.rerank_model,
            "hyde": settings.hyde,
            "hyde_model": settings.llm_model if settings.hyde else None,
            "git_hash": _git_hash(),
        }
    }
    for mode in ("product", "plain"):
        result[mode] = run_retrieval_eval(
            gold, retriever, resolver, mode=mode, k=args.k, as_of=args.as_of
        )
    name = args.name or (
        "retrieval" + ("_hyde" if settings.hyde else "") + ("_norerank" if args.no_rerank else "")
    )
    path = save_result(result, args.results_dir, name, today=date.today())
    summary = {m: {"recall_at": result[m]["recall_at"], "mrr": result[m]["mrr"]}
               for m in ("product", "plain")}  # fmt: skip
    print(json.dumps({"result_file": str(path), **summary}, indent=2))
    return 0


def main(
    argv: list[str] | None = None,
    *,
    fetcher: SecFetcher | None = None,
    repo: FactRepository | None = None,
    verifier: Verifier | None = None,
    llm: LLMPort | None = None,
    chunks: ChunkRepository | None = None,
    embedder: Embedder | None = None,
    retriever: Retriever | None = None,
    cached: Callable[[str], str | None] | None = None,
) -> int:
    """Keyword arguments are test injection points; the CLI leaves them unset."""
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
    it = sub.add_parser("ingest-text", help="download, chunk and embed 10-K/10-Q text")
    it.add_argument("--tickers", help="comma-separated; default is the companies file")
    it.add_argument("--companies-file", type=Path, default=DEFAULT_COMPANIES)
    it.add_argument(
        "--since",
        type=date.fromisoformat,
        default=date(2023, 1, 1),
        help="YYYY-MM-DD; filings filed on or after this (default covers fiscal 2022 onward)",
    )
    mode = it.add_mutually_exclusive_group()
    mode.add_argument(
        "--refresh",
        action="store_true",
        help="re-chunk and re-embed stale filings (parse changed), replacing their chunks",
    )
    mode.add_argument(
        "--audit",
        action="store_true",
        help="report missing/stale filings and stamp legacy rows; no download, no embedding",
    )
    gs = sub.add_parser(
        "build-goldset", help="write claims from indexed filing passages (paid LLM)"
    )
    gs.add_argument("--tickers", help="comma-separated; default is the companies file")
    gs.add_argument("--companies-file", type=Path, default=DEFAULT_COMPANIES)
    gs.add_argument("--per-company", type=int, default=4, help="passages per company")
    gs.add_argument("--seed", type=int, default=42)
    gs.add_argument("--as-of", type=date.fromisoformat, required=True)
    gs.add_argument("--out", type=Path, default=None)
    gs.add_argument(
        "--with-numeric",
        action="store_true",
        help="also add XBRL claims (true, wrong number, wrong period, direction) per company",
    )
    gs.add_argument(
        "--exclude",
        type=Path,
        action="append",
        default=[],
        help="golden set whose passages are skipped (e.g. the pilot); repeatable",
    )
    gs.add_argument(
        "--sonnet", action="store_true", help="use Claude Sonnet 5.5 instead of the default model"
    )
    er = sub.add_parser("eval-retrieval", help="Recall@k / MRR of filing search on a golden set")
    er.add_argument("--goldset", type=Path, required=True)
    er.add_argument("--as-of", type=date.fromisoformat, required=True)
    er.add_argument("--k", type=int, default=8)
    er.add_argument("--no-rerank", action="store_true", help="ablation: hybrid search only")
    er.add_argument("--no-hyde", action="store_true", help="ablation: no HyDE (default is on)")
    er.add_argument("--name", default=None)
    er.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    ev = sub.add_parser("eval", help="run a verifier on a test set and save a result file")
    ev.add_argument("--testset", type=Path, required=True)
    ev.add_argument("--verifier", default="plain_llm", choices=default_verifier_factory().names())
    ev.add_argument("--sample", type=int, default=None, help="random claims to check (seeded)")
    ev.add_argument("--seed", type=int, default=42)
    ev.add_argument("--name", default=None, help="result file suffix; default is the verifier")
    ev.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    ev.add_argument(
        "--max-usd",
        type=float,
        default=5.0,
        help="stop before a call that would push this run past this many dollars; also stops "
        "early if the run is projected to (cached answers cost 0)",
    )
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
        help="YYYY-MM-DD; facts and filings filed after this are invisible (required for "
        "every verifier that reads stored data: use the test set's snapshot date)",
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
        if args.verifier != "plain_llm" and args.as_of is None:
            parser.error(f"--as-of is required for --verifier {args.verifier}")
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
    elif args.command == "build-goldset":
        args.out = args.out or Path(
            f"data/testsets/gold/gold_seed{args.seed}_pc{args.per_company}"
            f"_asof{args.as_of.isoformat()}.jsonl"
        )
        if args.out.exists():
            parser.error(f"{args.out} exists; golden sets are frozen, pick a new --out")
        if args.sonnet:
            settings = settings.model_copy(update={"llm_model": "claude-sonnet-5-5"})
        llm = llm or build_llm(settings, tracer=build_tracer(settings), cache=build_cache(settings))
        sampler = chunks or build_chunk_store(settings, embedder or build_embedder(settings))
        resolver = SecCompanyResolver(fetcher or build_sec_fetcher(settings))
        if args.with_numeric:
            repo = repo or _repo(settings)
        return _build_goldset(args, settings, resolver, sampler, llm, repo)
    elif args.command == "eval-retrieval":
        if args.no_rerank:
            settings = settings.model_copy(update={"rerank_model": None})
        if args.no_hyde:
            settings = settings.model_copy(update={"hyde": False})
        retriever = retriever or build_retriever(settings)
        if settings.hyde:
            llm = llm or build_llm(
                settings, tracer=build_tracer(settings), cache=build_cache(settings)
            )
            retriever = with_hyde(retriever, settings, llm)
        resolver = SecCompanyResolver(fetcher or build_sec_fetcher(settings))
        return _eval_retrieval(args, settings, resolver, retriever)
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
        if args.command == "ingest-text":
            embedder = embedder or build_embedder(settings)
            store = chunks or build_chunk_store(settings, embedder)
            backfilled = store.backfill_filings()  # legacy chunks -> rows, no embedding
            print(json.dumps({"filings_rows_backfilled": backfilled}), file=sys.stderr)
            text_results = ingest_text(
                _tickers(args),
                resolver,
                SecFilingSource(fetcher),
                fetcher,
                store,
                embedder,
                since=args.since,
                cached=cached or partial(read_cached_text, settings.sec_cache_dir),
                refresh=args.refresh,
                audit=args.audit,
            )
            print(json.dumps([r.__dict__ for r in text_results], indent=2))
            return 1 if any(r.error or r.failed for r in text_results) else 0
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
