# FilingCheck

Pre-publication claim checking for financial content. Paste a draft (analyst note, fund factsheet, earnings article). FilingCheck extracts each factual claim, checks it against the company's SEC filings, and returns a verdict per claim with the source cited:

- **Supported**
- **Refuted**
- **Not Enough Info** (abstain, route to a human)

MSc Data Science capstone, Winter 2026/27. Deepak Katukuri.

> **Status (24 Nov 2026):** Sprints 0–2 done, Sprint 3 (retrieval + agent) largely built. The reviewer UI, API, human review queue and real-article test are **not built yet** (Sprint 4). Everything is run through the CLI today. Numbers marked *unsigned* come from gold sets that have not been hand-checked yet.

---

## 1. What problem it solves

- **Buyer:** compliance reviewers at US investment advisers (SEC Marketing Rule 206(4)-1 requires substantiating material facts in marketing). Also equity analysts, financial journalists/editors, investor-relations teams.
- **Business model:** per-seat subscription + per-document API pricing.
- **Worst possible error:** a false **Supported**. The design abstains rather than guesses.

Business questions every feature serves:

1. Does it catch wrong claims? Target: **false-supported rate < 5%**.
2. How much reviewer time does it save per document?
3. Does the full system beat a plain LLM and a plain RAG chatbot on accuracy and citations?
4. What does one document cost to check?
5. Which claim types can be automated, and which need a human?

---

## 2. Workflow: how a claim is checked

```
draft -> claim extractor -> numeric verifier (verifier "filingcheck")
              confident              -> verdict + XBRL citation
              abstains as metric_unknown / unsupported_claim / extraction_failed
                / sub_company_scope / causal_clause
                                     -> research agent (verifier "filingcheck_agent")
                                          loop, max 6 steps, per-claim $ cap
                                          each step = one typed action:
                                            filing_search | section_reader | xbrl_lookup | answer
                                          tools called through an MCP client
                                     -> guards in code -> verdict + citation, else Not Enough Info
```

### 2.1 Numeric path (`application/check_numeric.py`)

1. **Text screens** abstain before any LLM call for claims about a segment, product line, brand, region, or with a cause clause ("because inventory grew"). These go to the research agent.
2. **One LLM call** (Haiku) copies the metric, period and amount out of the claim text. It does not decide anything.
3. **Code** resolves the company (SEC ticker→CIK map) and the fiscal period (fiscal vs calendar is explicit everywhere), parses amount, sign and precision.
4. **XBRL lookup:** only facts filed on or before `as_of`.
5. **Verdict in code:**
   - **Supported** when the filed value rounds to the stated figure (within half the last stated digit) and the sign agrees.
   - **Refuted** for a wrong number, period or direction.
   - Ambiguous precision, unknown metric or missing period abstains with a typed reason.
6. Amount and sign for loss wording come from the claim text, not the LLM copy, so a dropped minus can't turn a sign error into Supported.

Supported metrics: revenue, net income, operating income, EPS (basic/diluted), total assets, total liabilities, cash, operating cash flow, R&D expense.

### 2.2 Research agent (`agents/claim_agent.py`)

- LangGraph agent. Each step returns **one typed action** (structured output, not native tool-use blocks), so runs replay from the cache and tests script them with a queued fake LLM.
- Tools live behind an **MCP server** (`tools/mcp_server.py`, `tools/filing_tools.py`) and are called through an in-memory MCP client. Tool rules (resolved company, at most 3 years, `as_of`) live in the tools, so an outside MCP client gets the same limits.
- **Caps:** 6 steps and `MAX_COST_PER_CLAIM_USD` (default $0.05, all calls counted). At the cap it abstains with `spend_cap`.
- **Guards in code override the model:**
  1. Supported/Refuted needs a citation whose chunk a tool returned in this run, and whose quote (≥ 20 chars) is in that chunk's text.
  2. Confidence ≥ 0.7.
  3. **Quote-vs-claim check:** a second Haiku call sees only the claim and the cited quote and answers supports / contradicts / neither. Supported needs "supports", Refuted needs "contradicts"; anything else becomes Not Enough Info.
- **Prompt rules:** a filing that never mentions the claim is *silent* (Not Enough Info, never Refuted); a quote stating the opposite direction means Refuted.

### 2.3 Retrieval (`docs/rag.md`)

```
10-K / 10-Q / 8-K HTML -> sections (by Item title) -> section-aware chunker (tables marked)
  -> BGE-M3 embedding (context line on embedding input only; stored text stays verbatim)
  -> Postgres `chunks` (pgvector + tsvector/GIN) + `filings` (one row per filing: parse_hash, n_chunks)
claim (+ HyDE passage) -> hard filters (cik, form set, fiscal year set, fiscal period, filed <= as_of)
  -> dense leg + keyword leg (same filters) -> RRF -> section boost -> optional reranker
```

- **Hard filters are never relaxed.** Too few hits means Not Enough Info. Section and exact year are soft boosts.
- **Filter first, then exact vector search.** No HNSW (it can return too few rows under filters).
- **HyDE on by default** (`HYDE=false` to disable): one cheap LLM call writes a filing-style passage used as an extra query, fused with RRF. Never cited.
- **Reranker off by default:** `RERANK_MODEL=BAAI/bge-reranker-v2-m3` turns it on. On the pilot set it lowered Recall@8; diagnosis is still pending.
- **Ingest bookkeeping:** `filings` table keyed `(accession, chunker_version)`; re-runs re-parse from the local cache, skip unchanged filings, flag `stale` ones; `--refresh` replaces them in one transaction; `--audit` reports missing/stale filings with no download or embedding. A filing that yields 0 chunks counts as a failure (exit 1).

---

## 3. Non-negotiable rules

- **The LLM never does arithmetic.** Growth, margins, ratios are computed in Python from XBRL values.
- **Every verdict carries a citation:** an XBRL fact (concept, period, value, accession) or a filing passage (accession, section, text span). No citation → Not Enough Info.
- **Abstain over guessing.** Low confidence → Not Enough Info → human.
- **Validate citations in code:** the cited span must exist in the source document.
- **Fiscal vs calendar periods are explicit** (`fiscal_year`, `fiscal_period`, `period_end` on every fact and claim).
- **Typed state between agents** (Pydantic), no free-form dicts.
- **Cap steps and spend per claim;** log both.
- **Treat drafts, retrieved text and tool output as untrusted data.** Tools are read-only with a network allow-list (sec.gov, data.sec.gov).
- **Never invent data, metrics or results.** Unknown = say so.

---

## 4. Architecture

Ports and adapters (hexagonal). `domain/` depends only on Protocols in `domain/ports.py`; every external system sits behind an adapter; `bootstrap.py` is the **only** composition root.

| Pattern | Where |
| --- | --- |
| Adapter | SEC clients, Anthropic, BGE-M3, Postgres, Langfuse; XBRL tag normalizer (many us-gaap tags → one `Metric`) |
| Factory | `bootstrap.py`: LLM factory, verifier factory (`plain_llm`, `plain_rag`, `filingcheck`, `filingcheck_agent`) |
| Strategy | retrieval modes, claim perturbation (number, period, direction) |
| Decorator | SEC: `Retrying(RateLimited(Cached(HttpClient)))`; LLM: `Traced(Cached(Retrying(provider)))`; retriever: HyDE, reranker |
| Chain of responsibility | verdict guards |
| Repository | `adapters/storage/` (facts, chunks, filings) |

Adapters translate third-party exceptions into `filingcheck.domain.errors`; SDK/HTTP exceptions never escape. Only errors with `retryable=True` are retried.

Full detail: `PLAN.md` (architecture, sprint plan), `docs/decisions.md` (dated design decisions), `docs/rag.md`, `docs/agent.md`, `docs/designs/sprint2_numeric_checking.md`, `experiments/experiment.md` (what is tuned vs fixed; calibration/conformal plan).

---

## 5. Repository layout

```
filingcheck/
  __main__.py          CLI entry point (all commands below)
  bootstrap.py         composition root (wires adapters, factories)
  config.py            Settings from env / .env (only place env vars are read)
  observability.py     logging + tracing setup
  domain/              models, ports (Protocols), errors, claim_text (amount/precision/quarter parsing), retrieval types
  application/         ingest, ingest_text, build_test_set, build_goldset, paraphrase, check_numeric (NumericVerifier)
  agents/              claim_agent.py (LangGraph research agent + guards)
  tools/               filing_tools.py, mcp_server.py (filing_search, section_reader, xbrl_lookup)
  retrieval/           chunking/section_chunker.py, search/hyde.py, search/rerank.py
  adapters/            sec/ (http, endpoints, company resolver, facts, filings, filing text, xbrl)
                       llm/ (anthropic, retry/cache/trace decorators)
                       embedding/ (BGE-M3, cross-encoder)  storage/ (postgres, chunk_store)
                       cache/redis.py  tracing/ (langfuse, null)
  eval/                runner, metrics, baselines, retrieval eval, failure attribution, results/ (dated JSON)
  api/                 empty: API arrives in Sprint 4
config/companies.txt   50 lines (comments + tickers); the scope list
data/                  gitignored: cache/sec, testsets/, logs/, backup/
docs/                  agent.md, rag.md, decisions.md, designs/, reports/, reviews/
scripts/               silent_sanity.py, opus_judge.py, hooks/
tests/                 unit/, integration/, smoke/, fakes.py, fixtures/
tasks/                 todo.md, lessons.md
ui/                    placeholder (Sprint 4)
```

---

## 6. Setup

Requirements: Python ≥ 3.11, [uv](https://docs.astral.sh/uv/), Docker.

```bash
cp .env.example .env      # fill in SEC_USER_AGENT and ANTHROPIC_API_KEY (+ LANGFUSE_* keys)
make install              # uv sync: venv + dev dependencies
make up                   # Postgres+pgvector (5433), Redis (6380), Langfuse (3000) + its Postgres
uv run filingcheck health # checks configuration, no external calls
```

### Environment variables (`.env`; never committed)

| Variable | Meaning | Default |
| --- | --- | --- |
| `SEC_USER_AGENT` | Name + email, **required by SEC** | empty |
| `SEC_MAX_RPS` | Request rate; SEC limit is 10/s | 8 |
| `LLM_PROVIDER`, `LLM_MODEL` | Provider and model | `anthropic`, `claude-haiku-5-5` |
| `ANTHROPIC_API_KEY` | API key | none |
| `LLM_TRAINING_CUTOFF` | `YYYY-MM-DD`; splits eval results before/after the model's cutoff | unset |
| `MAX_COST_PER_CLAIM_USD` | Per-claim spend cap for the agent | 0.05 |
| `DATABASE_URL` | Postgres | `postgresql://filingcheck:filingcheck@localhost:5433/filingcheck` |
| `REDIS_URL` | LLM answer cache; remove to disable | `redis://localhost:6380/0` |
| `EMBED_MODEL` | Local embedding model | `BAAI/bge-m3` |
| `RERANK_MODEL` | Cross-encoder; unset = off | unset |
| `HYDE` | HyDE query expansion | `true` |
| `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Tracing | `http://localhost:3000` |

A model must have an entry in `LLM_PRICE_PER_MTOK` (`config.py`) or the agent refuses to start (so it never runs uncapped). Listed: Haiku 5.5, Sonnet 5.5.

Docker host ports are 5433 (Postgres) and 6380 (Redis) so they don't clash with local installs. CI uses 5432/6379.

---

## 7. CLI reference

All commands: `uv run filingcheck <command>`.

| Command | What it does | Paid LLM? |
| --- | --- | --- |
| `health` | Check configuration | no |
| `sec-urls --cik N` | Print SEC endpoint URLs | no |
| `ingest [--tickers A,B] [--dry-run]` | Fetch XBRL company facts, store in Postgres | no |
| `build-testset [--limit N] [--seed S] [--as-of DATE] [--out F]` | Build labelled claims from stored facts (true + perturbed: number, period, direction) | no |
| `ingest-text [--tickers] [--since DATE] [--refresh \| --audit]` | Download, chunk, embed 10-K/10-Q text | no (local embeddings) |
| `build-goldset --as-of DATE [--per-company N] [--with-numeric] [--exclude F] [--sonnet]` | Write claims from indexed passages; validated against stores | **yes** |
| `eval-retrieval --goldset F --as-of DATE [--k 8] [--no-rerank] [--no-hyde]` | Recall@k / MRR of filing search | HyDE only |
| `eval --testset F --verifier V [--sample N] --as-of DATE [--max-usd X] [--sonnet]` | Run a verifier on a test set, save `eval/results/<date>_<name>.json` | **yes** |
| `paraphrase --testset F --out F [--sonnet]` | Rewrite a test set in news style; code rejects rewrites that change the label | **yes** |

Verifiers for `eval --verifier`: `plain_llm` (baseline 1), `plain_rag` (baseline 2: all-company search, one LLM call), `filingcheck` (numeric path), `filingcheck_agent` (numeric + research agent = the full system).

Typical run order:

```bash
make up
uv run filingcheck ingest                                   # XBRL facts for config/companies.txt
uv run filingcheck ingest-text --audit                      # what's missing/stale (offline)
uv run filingcheck ingest-text                              # filing text -> chunks (hours on first run)
uv run filingcheck build-testset --as-of 2026-11-03
uv run filingcheck eval --testset data/testsets/<set>.jsonl --verifier filingcheck_agent --as-of 2026-11-03 --max-usd 1
```

`--as-of` is required for evals: facts and filings filed after it are invisible, so labels cannot go stale. Re-run `ingest-text` before each eval/demo (freshness is manual by design; a quarter filed since the last ingest gets Not Enough Info).

---

## 8. Data

- **Scope:** 41 tickers across sectors (banks/insurers left out for now: different revenue tags), last ~3 fiscal years, 10-K and 10-Q, English only. 8-K Exhibit 99.1 not ingested yet.
- **Sources:** SEC `company_tickers.json`, submissions API, XBRL companyfacts, EDGAR filing HTML. FinQA/TAT-QA and hand-collected earnings articles are planned extras.
- **SEC fair access:** `User-Agent` header, under 10 requests/s, every response cached on disk (`data/cache/sec`).
- **Index (20 Nov):** 41 tickers, 635 filings, 150,268 chunks. INTC, GE and MCD 10-K chunks are all section `other` (no section boost). 21,924 XBRL facts ingested on 3 Nov.
- **Never committed:** `data/*` and `.env` are gitignored.

### Test sets (`data/testsets/`)

| Set | Claims | How made | Status |
| --- | --- | --- | --- |
| Template `seed42_limit2_asof2026-11-03` | 562 | Generated from XBRL facts | Frozen |
| Paraphrase | 542 | Sonnet 5.5 rewrites of the template set | Frozen; hand-check *unsigned* |
| Pilot gold | 46 | Mostly numeric, with evidence spans | Used to find bugs, **not held out**; *unsigned* |
| Silent | 19 | Not Enough Info: filing never mentions the claim | *unsigned* |
| Golden candidate | 252 (116 qualitative, 136 numeric), 34 companies | Built and validated against stores; 0 pilot overlap | Held out; *unsigned* |

Hand-check CSVs sit beside each set (`*.handcheck.csv`). `scripts/opus_judge.py` writes an Opus second-opinion CSV beside each sheet, but human sign-off is still needed.

---

## 9. Evaluation

Headline metric: **false-supported rate**. Also macro-F1, citation accuracy, Recall@k/MRR, tool calls/tokens/cost/latency per claim. Failure buckets (retrieval miss, refused on hit, wrong period, etc.) are attributed in each result file.

Every run writes `filingcheck/eval/results/<date>_<name>.json` with config, `as_of` and git hash. **Never overwrite old runs.** All numbers: Claude Haiku 5.5, `as_of` 2026-11-03, one run each.

**Numeric path vs plain LLM (Progress Report 2):**

| Set | System | False-supported (95% CI) | Macro-F1 |
| --- | --- | --- | --- |
| Template, 562 | Plain LLM | 5.2% (3.1–7.4%) | 0.51 |
| Template, 562 | FilingCheck | 0% | 1.00 (circular; don't quote) |
| Paraphrase, 542 | Plain LLM | 5.4% (3.2–7.8%) | 0.49 |
| Paraphrase, 542 | FilingCheck | 0% | 0.99 |

**Agent vs plain RAG (small sets, directional only):**

| Set | Verifier | Correct | False Supported | Cost |
| --- | --- | --- | --- | --- |
| Silent 19 | plain_rag / agent | 19/19 / 19/19 | 0 / 0 | $0.012 / $0.028 |
| Pilot 46 | plain_rag / agent | 32/46 / 46/46* | 0 / 0 | $0.030 / $0.053 |
| Candidate 252 (*unsigned*) | plain_rag | 126/252 | 0 | $0.156 |
| Candidate 252 (*unsigned*) | agent, before scope guard | 241/252 | 2 | $0.158 |
| Candidate 252 (*unsigned*) | agent, after scope guard | 245/252 | 0 | $0.21 (three runs combined) |

\*The pilot was used to find bugs, so 46/46 is not a held-out number.

**Retrieval (pilot, k=8):** with company/period filters Recall@8 is 80% (87% with HyDE); without them 50–57%, and falling as the index grows. Always quote the index size next to retrieval numbers. These are ceilings, because claims were LLM-written from the passage itself; the real-article set gives the honest figure.

Bugs the evals caught and the fixes are logged in `docs/agent.md` and `docs/decisions.md`: false Refuted from absence (quote-vs-claim check), direction flips, product-level and causal claims mapped to company metrics (scope guard), silent 0-chunk ingests.

---

## 10. Development

### Test-driven (mandatory)

1. Write a failing unit test first (red). 2. Minimum code to pass (green), refactor. 3. Add an integration test (real Postgres/Redis/files, no paid APIs) and a smoke test (real CLI entry point). 4. `make check` before every commit.

```bash
make test-unit          # pure logic + adapters with fakes (tests/fakes.py)
make test-integration   # real Postgres/Redis
make test-smoke         # CLI entry points
make test               # all three
make cov                # coverage, fails under 85%
make check              # ruff + ruff format --check + mypy + tests with coverage (same as CI)
make test-live          # real SEC/Anthropic calls: costs money, run by hand only
make down               # stop containers
```

- Quality gate on 22 Nov: **581 tests, 98.0% coverage**, lint and types green. `domain/` is checked with mypy `strict`.
- Never delete or weaken a test to make it pass. Tests marked `live` never run in CI.
- CI (`.github/workflows/ci.yml`): quality → unit → integration (Postgres + Redis services) → smoke. Pre-commit runs ruff.
- Secrets come from `.env` only.
- Explain non-obvious design choices in 2–3 lines and add a dated line to `docs/decisions.md`.
- `CLAUDE.md` holds the working rules for AI assistants in this repo (including the Graphify knowledge-graph refresh, `graphify-out/`).

---

## 11. Known limitations and open items

- **Hand-check sheets unsigned** (pilot, silent, paraphrase, candidate). Until signed, gold numbers are candidates.
- **Not built:** reviewer UI, API (`api/`), human review queue, real-article test set, evidence-based/calibrated confidence, conformal threshold, red-team (prompt-injection) test set, `mcp-serve` stdio command, 8-K Exhibit 99.1 ingest, query rewriting, calculator (growth/margin/ratio claims abstain), Q4/TTM derivation.
- **Guard gap:** guards prove the quote exists and the second check judges it; neither proves a *true-looking quote supports a subtle claim* beyond that Haiku check.
- **Scope gaps:** qualifiers after the metric ("cash, cash equivalents, and marketable securities"), name-based brands ("Disney+"), "net cash"/"net assets" pass as bare metrics.
- **Reranker:** off by default; why it lowered recall is undiagnosed.
- **Stale ORCL 10-Q** (`0001564590-23-003413`): decide whether to `ingest-text --tickers ORCL --refresh`.
- **Freshness is manual:** no daily or on-demand ingest.
- **Cost:** each qualitative claim first pays for the numeric extraction call; it belongs in cost-per-document.

---

## 12. Timeline

| Due | Deliverable | Status |
| --- | --- | --- |
| 9 Nov 2026 | Progress report 1 + LinkedIn post | done |
| 23 Nov 2026 | Progress report 2 (numeric verdicts) | draft: AI-use note and sign-offs pending |
| 7 Dec 2026 | Progress report 3 (hybrid retrieval, agents, RAG baseline) | in progress |
| 21 Dec 2026 | Progress report 4 (UI, API, human queue, deployment, full eval) | planned |
| 4 Jan 2027 | Final report (~5,000 words), real-article + timed reviewer test, cost analysis | planned |
| 18 Jan 2027 | Deck, 15–20 min video, 1–2 min pitch | planned |

Cut order if behind: production hardening, then cloud deployment, then React UI (Streamlit instead). Always ships: numeric checking with citations, hybrid RAG + RRF, MCP server wrapping RAG, qualitative claims, baselines.

**AI-use transparency (course rule):** note in each progress report where AI tools helped and what was decided by hand.
