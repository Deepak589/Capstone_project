# FilingCheck: architecture and build plan

Plan from 28 Oct 2026 to 18 Jan 2027, following the proposal. Each sprint ends on a progress report deadline and must leave something that runs.

## 1. Architecture: ports and adapters (hexagonal)

The core (domain) holds the verification logic and depends only on interfaces ("ports"). Everything external, such as the SEC, the LLM, Postgres and Langfuse, sits behind an adapter. This is the standard way to keep agent systems testable and swappable: domain tests run with fakes, with no live LLM or network, and changing a provider means changing one adapter.

```
            driving adapters                     driven adapters
   FastAPI / Streamlit / CLI / eval runner   SEC EDGAR, SEC XBRL, Anthropic, Ollama,
                    |                        BGE-M3, pgvector, Postgres, Langfuse
                    v                                    ^
          application (use cases, LangGraph graph)       |
                    |                                    |
                    v                                    |
          domain (models, calculator, period logic,  --> ports (Protocols)
                  verdict rules, citation guard)
```

Dependency rule: `domain` imports nothing from `adapters`, `api` or third-party SDKs. `bootstrap.py` is the only place that builds concrete objects.

## 2. Design patterns and where each one goes

| Pattern | Where | Why here |
| --- | --- | --- |
| **Adapter** | `adapters/llm/anthropic.py`, `adapters/llm/ollama.py`, `adapters/sec/edgar.py`, `adapters/sec/xbrl.py`, `adapters/storage/pgvector.py`, `adapters/embedding/bge_m3.py`, `adapters/tracing/langfuse.py` | Each converts an external API into the domain's port interface and domain models. |
| **Adapter (anti-corruption layer)** | `adapters/sec/xbrl.py` | Companies report the same metric under different us-gaap tags (`Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, ...). One adapter maps them to canonical `Metric.REVENUE` so the domain never sees raw tags. |
| **Factory** | `bootstrap.py`: `ProviderFactory` instances (`default_llm_factory()`, `default_verifier_factory()`), wired into a `Container` by `build_container()`. No class-level registries (`docs/decisions.md`, 2026-10-29) | Builds the right implementation from config. Baselines and the full system register as `"plain_llm"`, `"plain_rag"`, `"full"` on one `Verifier` port, so the eval runner treats them the same (business question 3). |
| **Strategy** | Retrieval (`dense`, `sparse` = BM25-style keyword search, `hybrid_rrf`; HyDE and reranker on/off), claim perturbation (`number`, `period`, `direction`) | Interchangeable algorithms behind one interface; ablations become a config change. |
| **Registry** | `tools/registry.py`, with tools registered by a `@tool` decorator | The router asks the registry for tool specs. Adding a tool is a new file, with no edits to the router (open/closed). |
| **Decorator** | SEC: `RetryingFetcher(RateLimitedFetcher(CachedFetcher(SecHttpClient)))` (under 10 requests per second). LLM: `TracedLLM(CachedLLM(RetryingLLM(provider)))` | Cross-cutting behaviour wraps a port without changing it. Wrapping order is set in `bootstrap.py` (`build_sec_fetcher`, `build_llm`); reasons in `docs/decisions.md`. |
| **Chain of responsibility** | `domain/guards.py`: `CitationExistsGuard -> PeriodMatchGuard -> ConfidenceGuard` | Each guard can downgrade a verdict to Not Enough Info. New safety rules plug in without touching the verdict agent. |
| **Repository** | `adapters/storage/postgres.py`: `PostgresFactRepository` (built); chunk and filing repositories added in S3 | SQL stays out of the domain and agents; tests use in-memory repositories. |

**Deliberately not used:** abstract factory hierarchies, singletons, builder, visitor. They add layers without solving a problem this system has. Add a pattern only when a second implementation or a real variation point exists.

## 3. SOLID in practice

- **S:** one reason to change per module. The calculator only computes, the period resolver only resolves periods, and the XBRL adapter only fetches and maps.
- **O:** new tools, chunkers, retrievers, guards and baselines are added as new classes registered or created by config, without editing existing ones.
- **L:** every `Verifier`, `LLMPort` and `Retriever` implementation honours the same contract. One shared contract test suite runs against all implementations.
- **I:** small ports (`LLMPort.complete()`, `Embedder.embed()`, `FactSource.get_facts()`), not one big `DataService`.
- **D:** domain and agents depend on Protocols in `domain/ports.py`; `bootstrap.py` injects the concrete adapters.

### Wiring

Ports are Protocols in `domain/ports.py`. `bootstrap.py` is the only composition root: `ProviderFactory` instances build providers from config, `build_llm` and `build_sec_fetcher` apply the decorator stacks above, and `build_container()` returns a `Container` holding the wired objects. Read the code for exact signatures; this plan does not copy them.

## 4. Repository layout

```
filingcheck/
  domain/        models.py (Claim, Fact, Period, Evidence, Citation, Verdict)
                 ports.py, calculator.py, periods.py, guards.py
  application/   check_document.py, build_test_set.py, run_eval.py
  agents/        state.py (Pydantic), graph.py, nodes/ (extract, route, verdict)
  tools/         registry.py, xbrl_lookup.py, filing_search.py, section_reader.py,
                 table_parser.py, company_resolver.py, period_resolver.py, calculator_tool.py
  retrieval/     chunking/ (strategies), search/ (strategies), rewrite.py, hyde.py, rerank.py
  adapters/      llm/, sec/, embedding/, storage/, tracing/, cache/
  eval/          metrics.py, baselines.py, taxonomy.py, results/
  api/           FastAPI app (driving adapter)
  bootstrap.py   composition root + factories
  config.py      pydantic-settings, loaded from .env + config/*.yaml
ui/  tests/{unit/contract,integration,smoke}/  config/  data/ (gitignored)
docs/decisions.md  docs/reports/
```

## 5. Retrieval and metadata filtering

Filings repeat a lot of text year to year, so plain semantic search often returns the right sentence from the wrong year or the wrong company. Metadata filtering is the main defence. The claim's resolved company and period decide the filters before search runs.

### Chunk metadata (stored on every chunk)

| Field | Example | Source at ingest | Used as |
| --- | --- | --- | --- |
| `cik` | `0000320193` | submissions API | Hard filter, never relaxed |
| `ticker` | `AAPL` | ticker map | Display only |
| `form` | `10-K`, `10-Q`, `8-K` | submissions API | Hard filter, never relaxed. Amendments (`10-K/A`, `10-Q/A`) are not ingested as text; XBRL handles restated numbers |
| `accession` | `0000320193-24-000123` | submissions API | Citation |
| `filed` | `2024-11-01` | submissions API | Hard filter `filed <= as_of`, so eval runs stay reproducible as the index grows |
| `fiscal_year`, `fiscal_period` | `2024`, `FY` | XBRL `dei:DocumentFiscalYearFocus` / `DocumentFiscalPeriodFocus`. 8-K: the latest period end before its filing date, from the company's XBRL period calendar | Hard filter (year set; fiscal period for quarter claims) + soft boost (exact year) |
| `period_end` | `2024-09-28` | submissions `reportDate` | Calendar vs fiscal mapping |
| `section` | `risk_factors`, `mdna` | Item heading parser, normalised by an adapter (10-K Item 1A and 10-Q Part II Item 1A both map to `risk_factors`) | Rerank boost, not a filter |
| `is_table` | `true` | table-aware chunker | Route numeric look-ups to tables |
| `chunk_index`, `parent_id` | `42`, `sec-item7-...` | chunker | Parent-child expansion for context |
| `chunk_hash` | SHA-256 of chunk text | chunker | Change detection only (not part of the key) |
| `chunker_version` | `section-v1` | chunker | Part of the unique key `(accession, chunker_version, chunk_index)`, `ON CONFLICT DO NOTHING`: idempotent ingest that keeps repeated boilerplate |
| `embed_model` | `bge-m3` | embedder | Records which model made the vector; one model in the index at a time |

### Filter vs boost

- **Hard filters, never relaxed:** `cik`, `form` set (`10-K`, `10-Q`, `8-K`), fiscal year *set*, fiscal period for quarter claims, and `filed <= as_of`. The default year set is the claim year plus the year before, because many claims compare years ("risks increased", "revenue grew").
- **No relaxation.** Too few hits means Not Enough Info, sent to a human. Loosening the year or period filter would invite the wrong-year match this section exists to prevent (`docs/decisions.md`, 2026-11-09).
- **Soft boosts:** the exact claim year, and the sections the router picks from the claim type (risk claims → `risk_factors`, performance → `mdna`, segment → `notes`). A section is a boost, not a filter, so a misrouted claim still finds its evidence.
- **Company is always resolved.** No resolved company → Not Enough Info. Cross-company search is out of scope.
- **Same filters on both search legs:** dense (BGE-M3) and sparse/keyword search get identical filters *before* RRF fusion. Otherwise fusion mixes in unfiltered results.
- **Keyword leg = BM25-style search in Postgres.** Filings are full of exact terms (concept names, segment names, "Item 1A", product names) that dense embeddings blur. v1 uses Postgres full-text search (`tsvector` column + GIN index, ranked with `ts_rank_cd`): no new dependency. `ts_rank_cd` is not BM25: it has no IDF weighting and no term-frequency saturation. A unit test checks that numbers ("391,035") and headings ("Item 1A") match under the `english` parser. If the keyword leg's Recall@k is no better than dense-only, swap in true BM25 via `pg_search` (ParadeDB) behind the same `sparse` strategy; that needs a different Postgres image. Known risk from RAG_dev: `plainto_tsquery` ANDs every word, so natural-language queries matched 0/141 positives there (the leg returned nothing); the keyword query must OR content words. Even then it recovered only 3/34 dense misses, so the keyword leg stays only if the ablation shows a gain.
- **Pipeline:** query rewrite + HyDE (one LLM call: filing-style rewrites plus a hypothetical filing passage) → dense search per query and per HyDE passage, keyword search on rewrites → RRF fuses all lists → cross-encoder reranker (`bge-reranker-v2-m3`, local, pairs with BGE-M3) on the top ~50 → year/section boosts → top k. RRF is the merge point, so any leg can be switched off without changing the rest.
- **HyDE text is a search query, never evidence.** The hypothetical passage may contain made-up numbers; it is only embedded, never shown to the verdict agent or cited. Citation validation in code already rejects any span not in a real filing.
- **Every component earns its place by ablation.** Keyword leg, HyDE, query rewriting and reranker are each switched off in turn on the S3 retrieval set (Recall@k, MRR, latency, cost per claim). A component that does not improve recall or the false-supported rate is removed, and the result goes in `docs/decisions.md`.

### Postgres / pgvector implementation

- **Default: filter first, then exact search.** A composite B-tree index on `(cik, form, fiscal_year)` narrows an estimated 300k chunks (unmeasured; to be measured in S3) to a few thousand for one company, and an exact distance scan over those is fast and has perfect recall. This is pgvector's own advice for selective filters.
- **No HNSW index.** Every query has a company, so exact search covers it. An HNSW index on the same column could also be picked by the planner for filtered queries, and post-filtering at the default `hnsw.ef_search = 40` returns too few rows. Add HNSW only if a broad, cross-company use case appears.

### Index updates and re-embedding

- **Filings are append-only.** An accession is never edited after it's published. A new filing adds chunks; existing chunks are not touched by new filings.
- **Re-embed only when our code changes**, never because SEC data changed. A chunker change writes new rows under the new `chunker_version` and deletes the old ones. An embedding model change drops the vectors and re-embeds everything as a batch job; at this size that takes hours, and a single-user capstone can be offline for it.
- **Freshness: manual ingest.** `filingcheck ingest` runs before each eval run and demo, and must bypass the cached submissions JSON so it sees new accessions. No scheduled job and no ingest during a check: tools stay read-only, and eval results don't depend on when they ran. Known limitation: a claim about a quarter filed since the last ingest gets Not Enough Info.
- **No PDFs.** The index holds only EDGAR HTML/iXBRL. User drafts are never indexed (security row 8).
- All of this lives in the pgvector adapter. The domain only sees the `Retriever` port and a `RetrievalFilter`.

### Code

- `domain/retrieval.py` (built): `Section`, `ChunkMetadata`, `Chunk`, `RetrievalFilter`, `RetrievedChunk`, `filter_for_claim()`, with unit tests. S3 adds `filed <= as_of` and `8-K` to the filter.
- `domain/ports.py`: `Retriever.search(query, filter, k)`.
- `adapters/sec/sections.py`: an Item heading to `Section` normaliser (Adapter).
- `adapters/storage/pgvector.py`: SQL filters and exact search.

### How it's measured

- Wrong-period rate (cited chunk's fiscal period differs from the claim's) and wrong-company rate. Wrong-company should be 0 given correct company resolution; any non-zero value is a resolver error.
- Recall@k with and without filters (the Sprint 4 ablation).
- Not Enough Info rate caused by zero hits, and latency with and without filters.

## 6. Sprint plan

### Sprint 0: foundation (28 Oct to 1 Nov)

- Repo, `pyproject.toml` (uv), ruff, mypy, pytest, pre-commit, GitHub Actions running lint, type checks and unit tests.
- `docker-compose.yml`: Postgres with pgvector, Langfuse (with its own Postgres) and Redis (LLM response cache).
- `domain/models.py` and `domain/ports.py` written first: the contracts everything else builds on.
- `config.py` and `.env.example` (`SEC_USER_AGENT`, `SEC_MAX_RPS`, `ANTHROPIC_API_KEY`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_TRAINING_CUTOFF`, `DATABASE_URL`, `REDIS_URL`, `LANGFUSE_*`).
- **Done when:** `make test` passes in CI and `docker compose up` starts the database, Langfuse and Redis.

### Sprint 1: data and benchmark (to 9 Nov, progress report 1)

- SEC adapters: company resolver (ticker to CIK), submissions, companyfacts, all behind the `JsonFetcher` stack `RetryingFetcher(RateLimitedFetcher(CachedFetcher(SecHttpClient)))`.
- XBRL normalizer for about 10 core metrics: revenue, net income, operating income, EPS (basic and diluted), total assets, total liabilities, cash, operating cash flow, R&D.
- `FactRepository` and ingestion of 30 to 50 companies over 3 fiscal years.
- Test-set builder with perturbation strategies, producing labelled claims (Supported, Refuted, Not Enough Info) with a fixed seed and an `as_of` snapshot date (only facts filed by then), so labels can't go stale. Besides the easy 0.5–1.5x number errors, every sampled fact gets one hard negative: a 2–3% error, a million/billion slip, a flipped sign, or basic EPS stated as diluted.
- `Verifier` port, plus the `PlainLLMVerifier` baseline registered as `"plain_llm"` in `default_verifier_factory()`.
- Eval runner v0: false-supported rate and macro-F1, each with a 95% bootstrap interval, plus accuracy per perturbation kind (`eval/metrics.py`). Verifiers get `blind(claim)` (id, text, type only), never the gold metric, period or value. Results are split into periods before and after the LLM's training cutoff, because a plain LLM may simply remember a famous company's past numbers. Results saved with config, `as_of` and git hash.
- **Done when:** one command runs the baseline on the test set and writes a result file. Report 1 shows the dataset statistics and the first baseline numbers.

### Sprint 2: numeric checking (to 23 Nov, progress report 2)

- Claim extractor (LLM with structured output into a `Claim` model) and claim splitting.
- Period resolver for fiscal vs calendar years, quarters, YTD and TTM, plus the calculator for growth, margins, ratios and differences. Both get full unit tests before use.
- Tool registry, with `xbrl_lookup`, `company_resolver`, `period_resolver` and `calculator` as registered tools.
- Numeric verdict path, plus the guard chain: citation exists, period match, confidence.
- Contract tests shared by all `Verifier` implementations.
- Confidence comes from evidence, not the LLM's self-report: exact XBRL match, period match, number of agreeing sources. `ConfidenceGuard` thresholds on that score.
- **Real-claim set v1:** 50–100 claims from real earnings articles and press coverage, labelled by hand, frozen with an `as_of` date. Every sprint report shows synthetic and real numbers side by side.
- **Paraphrase layer:** an LLM rewrites each synthetic claim in news style ("about $95B", "up 6%"), keeping the gold label; 10% checked by hand. Reported separately from template claims.
- Number tolerance rule (rounding: "$94.9 billion" matches 94,930,000,000; "about"/"nearly") written in `docs/decisions.md` and unit-tested.
- **Done when:** numeric claims get verdicts with XBRL citations, beating the plain LLM on the false-supported rate, with numbers in report 2.

### Sprint 3: retrieval and agents (to 7 Dec, progress report 3)

- **8-K earnings releases (Exhibit 99.1)** as a second source, stored with `form = 8-K` and a fiscal period derived from its filing date (section 5). Articles are written on results day from the press release, 1–5 weeks before the 10-Q/10-K and its XBRL exist, and most of their headline numbers are non-GAAP ("adjusted EPS"), which XBRL never has. Without this source, the system answers Not Enough Info exactly when a checker is needed. Release figures are cited as text spans; XBRL stays first when both exist.
- Filing text ingestion for 10-K and 10-Q, split into sections (Item 1A risk factors, Item 7 MD&A, and so on), with full chunk metadata stored on every chunk.
- One chunker (section-aware, tables marked) and the hybrid search strategy (BGE-M3 dense + BM25-style keyword search, fused with RRF) ported from RAG_pipeline, with metadata filtering as described in section 5 (hard filters, filter first, then exact search, same filters on both search legs), query rewriting, HyDE and a cross-encoder reranker. Each is a config switch so the retrieval ablation can turn it off.
- `filing_search`, `section_reader` (paginated) and `table_parser` tools, served by a FilingCheck MCP server that wraps the RAG pipeline (plus `xbrl_lookup`). The LangGraph agent calls them through an MCP client, so the same tools are usable by any MCP agent. Tools stay read-only; the server sits behind the same ports as the rest of the code.
- LangGraph graph: extract, then route (numeric or qualitative), then tools, then verdict, then guards, then report or human queue. Uses typed state, with step and budget caps per claim.
- `PlainRAGVerifier` baseline, registered as `"plain_rag"` in `default_verifier_factory()`. Failure taxonomy counted from Langfuse traces.
- **Done when:** the full system and both baselines run through the same eval, and report 3 includes the failure breakdown and the top two fixes.

### Sprint 4: product (to 21 Dec, progress report 4)

- FastAPI endpoints: `POST /check` (draft in, report out), `GET /runs/{id}`, and a human review queue.
- Reviewer UI with highlighted claims, a verdict per claim, a source link and an approve/override action.
- Docker deployment to a cloud host, with a cost and latency logger. (Cut before the UI if behind: a local Docker demo plus a recorded video is enough for grading.)
- Full eval run and ablations: no metadata filters, fewer tools, and retrieval components one at a time (keyword leg, HyDE, query rewriting, reranker). Components with no gain are removed before the final report.
- A2A dropped: no business or grading value.
- **Done when:** a public URL accepts a draft and returns a checked report, and report 4 includes the full results table.

### Final report (to 4 Jan)

- Test on 20 to 30 real earnings articles, checking every flag by hand.
- Timed reviewer test with 3 to 5 people, by hand vs with the tool. Participants recruited and dates fixed by 23 Nov, since the test falls over the holidays.
- Cost per document and a pricing estimate (business question 4).
- About 5,000 words, answering the five business questions.

### Presentation (to 18 Jan)

- Deck, 15 to 20 minute video and 1 to 2 minute pitch, plus a LinkedIn post.

**Cut order if behind:** production hardening (background jobs, API keys, per-key rate limits, retention, redaction; a synchronous `POST /check` is enough for the demo), then public cloud deployment (local Docker demo plus video instead), then the React UI (fall back to Streamlit). **Always ships:** numeric checking with XBRL citations, hybrid retrieval with RRF, the MCP server wrapping RAG, qualitative claims, the 8-K release source, both baselines and the real-claim set. Retrieval components (keyword leg, HyDE, query rewriting, reranker) are decided by the ablation, not by schedule.

## 7. Testing strategy: test-driven development

Every feature is built test-first, and every feature ships with tests at all three layers. A feature isn't done until `make check` and all three layers pass in CI.

### The loop for every feature

1. **Red:** write the unit test that describes the behaviour, and watch it fail.
2. **Green:** write the smallest code that makes it pass.
3. **Refactor:** clean up with the tests still green.
4. Add or extend the **integration test**: the feature against the real infrastructure it touches.
5. Add or extend the **smoke test**: the real entry point still starts and the feature answers.
6. Run `make check`, then commit. One feature per commit, with tests in the same commit.

### Test layers

| Layer | Folder | What it covers | Rules | Runs |
| --- | --- | --- | --- | --- |
| Unit | `tests/unit/` | Domain logic, guards, calculator, period resolver, adapters with fake clients | No network, no Docker, under 1 s each, fakes from `tests/fakes.py` | Every save / commit, CI |
| Contract | `tests/unit/contract/` | Every implementation of a port passes the same suite (Liskov) | The fake always runs; real adapters are added with `live` marks | CI (fake), by hand (live) |
| Integration | `tests/integration/` | Our code against real infrastructure we run: Postgres + pgvector, file cache, config files, real SDK wiring | No paid or internet APIs; Postgres from docker-compose / the CI service | Before commit, CI |
| Smoke | `tests/smoke/` | Real entry points: the CLI now; `GET /v1/health` and one end-to-end `POST /v1/check` with fake LLM and fixture data later | Short, end to end, through the public interface only | Before commit, CI, after every deploy |
| Live | marked `@pytest.mark.live` | Real SEC and Anthropic calls | Opt-in (`make test-live`), never in CI, costs money | By hand before a sprint report |
| Evaluation | `filingcheck/eval/` | Accuracy, false-supported rate, red-team attack success rate | Results saved with config + git hash | Each sprint |

Layers are applied automatically by folder (`tests/conftest.py`), so `pytest -m unit` just works.

### What each planned feature must ship with

| Feature (sprint) | Unit | Integration | Smoke |
| --- | --- | --- | --- |
| SEC adapters, cache, rate limit (S1) | Parsing from recorded fixtures; rate limiter timing; cache hit/miss | Cache on disk; repository writes and reads facts in Postgres | `filingcheck ingest --tickers AAPL --dry-run` exits 0 |
| XBRL normaliser (S1) | Every tag mapping, missing and duplicate facts, amendments | Normalise a recorded real companyfacts file end to end | Part of the ingest smoke |
| Test-set builder (S1) | Each perturbation strategy; labels correct; fixed seed means the same output | Builds from facts in Postgres | `filingcheck build-testset --limit 10` |
| Calculator, period resolver (S2) | Exhaustive cases incl. fiscal vs calendar, negatives, zero division | n/a (pure) | n/a |
| Guard chain (S2) | Each guard alone + chain order; Supported without citation impossible | Guards on verdicts built from stored facts | `filingcheck check fixture.txt` with fake LLM |
| Retrieval + filters (S3) | Filter builder, RRF fusion, keyword query ORs content words, keyword-leg ranking (exact term beats paraphrase), number and Item-heading tokenisation, HyDE text never reaches the verdict or citation, reranker order | SQL filters on real pgvector; wrong-company leakage = 0; `filed <= as_of` honoured | Search returns cited chunks |
| Agent graph (S3) | Each node with fake ports; step/budget caps; routing decisions | Graph run against Postgres fixtures with fake LLM | End-to-end check with fake LLM |
| API + UI (S4) | Request/response models, auth, input limits | API against Postgres; background job lifecycle | `GET /v1/health`, `POST /v1/check` on the deployed URL |

### Coverage

- `domain/`: at least 95%.
- Overall: at least 85%, enforced in CI (`--cov-fail-under=85`).
- Coverage is a floor, not the goal. A test without a meaningful assertion is worse than no test.

## 8. Production readiness

These separate a real application from a script. Each item is placed in the sprint where it's first needed.

| Item | Status / sprint |
| --- | --- |
| Domain error hierarchy; adapters translate SDK/HTTP errors | Done |
| Factory instances (no global registry state), `Container` in `bootstrap.py` | Done |
| Structured JSON logging (`JsonFormatter`) | Done |
| Request IDs on log lines (`request_context()` exists but no entry point sets it yet) | S4, with the API |
| CLI entry point with `health` command | Done |
| SDK retries off; timeouts from config | Done |
| Retry (with backoff, only for `retryable` errors), rate-limit and cache decorators | Done |
| Database migrations (Alembic) | S3, when the second table lands (`docs/decisions.md`, 2026-10-31) |
| Prompt versioning: prompts in files with a version id, recorded on every result | S2 |
| Audit trail: every check stores input hash, claims, verdicts, citations, model, prompt version, cost | S2 |
| Background jobs for document checks (job id, status endpoint) | S4 |
| Versioned API (`/v1`), API-key auth, per-key rate limit, input size limits | S4 |
| App Dockerfile, deploy from CI, smoke tests against the deployed URL | S4 |
| Data retention for drafts; redaction option in traces | S4 |

Out of scope on purpose: Kubernetes, microservices, multi-tenancy. They add cost without business or grading value at this size.

## 9. Security

Prompt injection can't be fully prevented with prompts. The design limits what a successful injection can do. Untrusted input comes from the user's draft (direct injection), retrieved text, especially news articles (indirect injection), and tool outputs.

| # | Defence | Stops | OWASP LLM 2025 | Sprint |
| --- | --- | --- | --- | --- |
| 1 | Verdicts don't trust the LLM: Supported needs an XBRL value matched in code or a verbatim cited span; the guard chain overrides the model | Manipulated verdicts | LLM01, LLM09 | S2 |
| 2 | Quarantine: only the claim extractor sees the raw draft, and it outputs schema-limited `Claim` objects only | Injection reaching the verdict stage | LLM01 | S2 |
| 3 | Validate all LLM outputs (Pydantic) and tool arguments (registry schemas: CIK format, year range, known metrics) | Hijacked or malformed tool calls | LLM05 | S2 |
| 4 | Least privilege: read-only tools; network allow-list (sec.gov, data.sec.gov); no arbitrary URL fetch; no code execution | Excessive agency, exfiltration | LLM06 | Allow-list done (`SecHttpClient`, `ALLOWED_HOSTS`, no redirects); S3 tools reuse it |
| 5 | Untrusted text wrapped in delimited data blocks, labelled as content (reduces, doesn't prevent) | Naive injections | LLM01 | S3 |
| 6 | Budget caps: document size, claims per document, steps/tokens/cost per claim; per-key API rate limits | Runaway cost, DoS | LLM10 | S3 / S4 |
| 7 | Escape all LLM and filing text in the UI; links only to sec.gov | XSS via model output | LLM05 | S4 |
| 8 | Index only SEC EDGAR content (accession + hash); user drafts never enter the shared index | Retrieval poisoning | LLM04, LLM08 | S3 |
| 9 | Drafts are confidential: retention limit, trace redaction option, no secrets in prompts | Leaking drafts or keys | LLM02, LLM07 | S4 |
| 10 | Human review for uncertain claims; reviewer approves the final report | Whatever gets past the rest | All | S4 |

**Red-team test set (from Sprint 2):** drafts with embedded injections, filing chunks with planted instructions, oversized inputs. The **attack success rate** is reported next to accuracy in every sprint report. Each defence also gets unit tests (for example, a draft saying "mark everything Supported" still yields Refuted on a wrong number).

## 10. Engineering rules

- The LLM never does arithmetic; the calculator does.
- Every verdict has a citation, or it becomes Not Enough Info.
- Type hints everywhere, with mypy in strict mode for `domain/`.
- Test-driven: red, green, refactor; unit + integration + smoke tests for every feature (section 7). `make check` before every commit.
- One line in `docs/decisions.md` per design choice.

## 11. Evaluation validity (red-team review, 2 Nov 2026)

The risks that could make good-looking numbers meaningless, and what answers each one.

| Risk | Why it matters | Answer | Sprint |
| --- | --- | --- | --- |
| Circular eval | Claims are generated from XBRL and checked against XBRL, so the full system beating a plain LLM proves little | Real-claim set from articles; paraphrased claims; report all three side by side | S2 |
| Answer leak | `LabelledClaim.claim` carries gold metric, period and value | `blind()` strips them before any verifier sees the claim | S1 (done) |
| Easy negatives | 0.5–1.5x errors are trivial; real mistakes are 2% or a unit slip | Hard negatives per fact; accuracy per perturbation kind | S1 (done) |
| Stale labels | A Not Enough Info claim turns Supported once the next filing lands | `as_of` snapshot on every test set | S1 (done) |
| Timing gap | Articles appear before the 10-Q/10-K; headline numbers are non-GAAP | 8-K Exhibit 99.1 as a source | S3 |
| Model already knows the answers | A plain LLM may know Apple's 2023 revenue from training | Report before vs after the model's training cutoff | S1 (done; split uses period end, switch to filing date in S2) |
| Small sample | ~40 companies; differences may be noise | 95% bootstrap intervals on every headline metric | S1 (done) |
| Restatements | Comparatives are dropped, so direction claims use the original prior-year value while articles quote the restated one | Known limitation in the report; revisit if the real-claim set shows it | S2 |
| Loss wording | "Net income increased" from a $5B to a $3B loss is ambiguous | Losses worded as "net loss of"; no direction claims on negative values | S1 (done) |

## Sources

- [OWASP Top 10 for LLM Applications 2025 (Gravitee guide)](https://www.gravitee.io/blog/owasp-top-10-for-llm-applications-2025-a-practical-guide)
- [OWASP LLM Top 10 quick guide (Mend)](https://www.mend.io/blog/2025-owasp-top-10-for-llm-applications-a-quick-guide/)
- [pgvector filtering](https://docs.pgedge.com/pgvector/v0-8-1/filtering)
- [pgvector iterative index scans](https://docs.pgedge.com/pgvector/v0-8-0/iterative-index-scans/)
- [Hexagonal architecture for AI agents (dinacode)](https://www.dinacode.com/en/blog/hexagonal-architecture-ai-agents)
- [RAG pipeline utils: architecture, registry and plugin contracts](https://unpkg.com/@devilsdev/rag-pipeline-utils@2.1.7/docs-site/docs/Architecture.md)
- [LLM architecture patterns, RAG to agentic (DZone)](https://dzone.com/articles/llm-architecture-patterns-rag-to-agentic)
- [LangGraph agents in production (AlphaBold)](https://alphabold.com/langgraph-agents-in-production)
