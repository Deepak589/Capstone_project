# Todo

## Sprint 1 (due 9 Nov)
- [x] Company resolver: unit, integration, decision. Smoke goes with `ingest` below.
- [x] Companyfacts adapter (`SecFactSource`) + XBRL normalizer: unit, integration, decision.
- [ ] Submissions adapter (filing list per company) → moved to S3 (needed for filing text and index freshness).
- [x] `FactRepository` (Postgres): integration tests against real Postgres (8), decision logged. Runs on host port 5433.
- [x] `filingcheck ingest --tickers AAPL --dry-run`: smoke test (`tests/smoke/test_cli_data.py`, recorded fetcher, no network).
- [x] Test-set builder core (`application/build_test_set.py`, 10 unit tests, make check green).
- [x] Test-set builder: Postgres integration test, `build-testset` smoke, company list (`config/companies.txt`, 41 tickers), `ingest` CLI + smoke.
- [x] Run the real `filingcheck ingest`: 41/41 ok, 193 (DIS) to 699 (NFLX) facts, 21,924 total (3 Nov).
- [x] `PlainLLMVerifier` baseline via `VerifierFactory` (`Verifier` now returns `Prediction`).
- [x] Eval runner v0 + `filingcheck eval` CLI (macro-F1, false-supported rate, result file with config + git hash).
- [x] Hard negatives, loss wording, `as_of` snapshot in test-set builder (+ `--as-of` CLI).
- [x] XBRL normalizer: subsequent-event facts no longer drop a filing.
- [x] `eval/metrics.py`: false-supported rate, macro-F1, bootstrap CI, per-perturbation accuracy, `blind()`.
- [x] Eval runner uses `blind()` and reports CIs + per-perturbation table + pre/post LLM-cutoff split.
- [x] Regenerate test sets with `--as-of 2026-11-03` (limit10: 2,781 claims; limit2: 562).
- [x] Plain-LLM sample-100 run (3 Nov): false-supported 21.4% (CI 12.5–30.7%), macro-F1 0.58, $0.24 → `filingcheck/eval/results/2026-11-03_plain_llm_sample100.json`.
- [x] Commit, so result files carry a clean git hash (not `-dirty`). Pushed (8 Nov).
- [x] `LLM_TRAINING_CUTOFF=2026-06-30` in `.env`: Haiku 5.5 and Sonnet 5.5 both list "Jun 2026" (models overview, 8 Nov); month only, end of month used.
- [ ] Full plain-LLM run on Haiku 5.5, `seed42_limit2_asof2026-11-03` (562 claims, ~$0.07 est. at Haiku prices) with the cutoff set. Needs Deepak's go-ahead (paid API).
- [~] Report 1 + LinkedIn post drafted in `docs/reports/`; fill baseline numbers, cost per claim, AI-use note (Deepak's wording). The 21.4% figure is Sonnet 5.5 on 100 claims: replace with the Haiku run or label it.
- [x] `RetryingLLM` decorator before a full 2,781-claim run.
- [x] Langfuse project + API keys in `.env`.

## Next sprints (from red-team review, see PLAN.md section 11)
- [ ] S2: recruit 3–5 reviewers for the timed test and fix dates (by 23 Nov). Start now: needs lead time.
- [ ] S2: claim extractor, period resolver + calculator (tests first), tool registry, numeric verdict path + guard chain, evidence-based confidence (PLAN.md Sprint 2).
- [ ] S4 (moved 15 Nov, T10): real-claim set v1 (50–100 hand-labelled claims from articles, with `as_of`).
- [x] S2: paraphrase layer (`filingcheck paraphrase`, 15 Nov). Hand-check CSV done by Deepak (55/55).
- [ ] S2: evidence-based confidence; number tolerance rule.
- [ ] S3: chunk index append-only by accession; `chunk_hash`/`chunker_version`/`embed_model` columns; daily + on-demand ingest (PLAN.md section 5, decided 8 Nov).
- [ ] S3: 8-K Exhibit 99.1 ingestion with `source_kind` on chunks and citations.
- [ ] S3: hybrid retrieval = BGE-M3 dense + BM25-style keyword leg (Postgres FTS, `ts_rank_cd`) fused with RRF; same filters on both legs.

## Known gaps
- Q4 facts are not derived (10-Qs don't report Q4; Q4 = FY − 9M YTD). Add when a claim needs it.
- Cash flow items in 10-Qs are YTD only, so quarterly operating cash flow is missing until Q derivation exists.

## LLM infra (3 Nov): retry, Redis cache, Langfuse tracing
1. [x] `RetryingLLM` (retryable errors only, backoff) → verify: unit tests with fake clock
2. [x] `KeyValueCache` port + `RedisCache` adapter (fail-open) → verify: unit (fake client) + integration (real Redis)
3. [x] `CachedLLM` exact-match cache (key = sha256 of model/messages/schema/max_tokens) → verify: unit; hit flagged `cached`
4. [x] `Tracer.generation` + `LangfuseTracer` + `TracedLLM` → verify: unit with fake Langfuse client
5. [x] Wire in `bootstrap` (traced(cached(retrying(llm)))), Redis in compose + CI, settings, health → verify: integration + smoke, `make check`
6. [x] Run Redis + Langfuse via `make up` → verify: containers healthy, Redis round-trip

### Review (3 Nov)
- 201 tests, 97.4% coverage, `make check` green. All 4 containers healthy.
- Integration test caught a real bug the unit tests missed: cache hits without a schema were treated as corrupt (duplicate `parsed` kwarg). Fixed with a unit test added first.
- Not done: Langfuse keys (need UI sign-up), per-claim trace grouping (comes with LangGraph in S3), circuit breaker for a hung Redis.

## Paraphrase set (15 Nov, review T10)
1. [x] Back up frozen template set → `data/backup/`, SHA matches
2. [x] `check_rewrite` label guard + `paraphrase_claims` (tests first, 33 unit) → verify: red then green
3. [x] `filingcheck paraphrase` CLI, frozen output, manifest, 10% hand-check CSV (2 smoke) → `make check` green, 244 tests, 97.5%
4. [x] Sonnet 5.5 run on 562 claims → 542 kept; first pass kept 491, checker missed "EPS", "more/less than a year earlier", "McDonald's"; fixed with tests, rerun from cache
5. [x] Plain-LLM Haiku eval → `filingcheck/eval/results/2026-11-15_plain_llm_haiku_paraphrase.json`
6. [x] Deepak hand-checks `data/testsets/paraphrase/*.handcheck.csv` (55/55 `label_still_correct` filled)

### Review
- Plain LLM on the same 542 claims: template FSR 5.4% (CI 3.2–7.6), F1 0.51; paraphrase FSR 5.4% (CI 3.2–7.8), F1 0.49. No real change: the plain LLM never relied on template wording. The set exists for the FilingCheck extractor, which is the part a template could flatter.
- 88/542 predictions (16%) flip between wordings of the same fact: the plain LLM's answers are wording-sensitive noise.
- Integration test not added: the command touches only files and the LLM port; the smoke test covers real file I/O through the CLI.

## Numeric verifier, lean (15 Nov)
1. [x] `domain/claim_text.py`: amount + precision parsing, rounding rule, quarter words (28 unit tests); paraphrase checker reuses it
2. [x] `application/check_numeric.py` `NumericVerifier` (`filingcheck`): text screens, 1 LLM extraction, code grounding, resolver, facts ≤ as_of, value/direction verdicts with XBRL citations, typed `NeiReason` (30 unit tests)
3. [x] Wiring: `FACTS_AS_OF` setting, factory entry (calls `create_schema()` first), `eval --as-of` required for filingcheck → factory unit, Postgres integration (oracle extractor reproduces every template label), CLI smoke; `make check` green, 304 tests, 98%
4. [x] Full evals (Haiku 5.5, as_of 2026-11-03) → `filingcheck/eval/results/2026-11-15_filingcheck_haiku_{template,paraphrase}_2.json`
5. [x] Hand-check the paraphrase CSV (Deepak, 55/55)
6. [ ] Prompt caching for the extraction system prompt (most of the ~1.5k input tokens per claim)
7. [ ] S3: RAG + agents (qualitative claims), 8-K source

### Review
- First full run: 0 false Supported, but loss claims abstained: the LLM writes "-$9.2 billion" for "a loss of $9.2 billion", which failed the verbatim check. Fix: amount and sign come from the text; the LLM copy only has to agree on digits (a dropped minus could otherwise make a sign error Supported). Rerun from cache.
- Results, same claims: FilingCheck false-supported 0% on both sets vs plain LLM 5.2% (template) / 5.4% (paraphrase). Macro-F1 1.00 / 0.99 vs 0.51 / 0.49. Every FilingCheck miss is an abstention.
- Template F1 1.00 is circular (claims made from the same XBRL facts): quote the paraphrase number. Real-article set (S4) is the honest test.
- Remaining paraphrase misses: single-letter tickers (F, T) the extractor doesn't resolve, one null metric. Safe abstentions.
- ~1,530 input + 83 output tokens per claim, 0 errors.

## Sprint 3: RAG + agents (started 16 Nov, due 7 Dec)
1. [x] `adapters/sec/filing_text.py`: filing HTML -> blocks (text/table) -> sections by Item title -> verify: unit on fixture HTML (ToC skipped, 10-K and 10-Q titles map to same `Section`)
2. [x] `retrieval/chunking`: section-aware chunker, tables marked, `chunk_hash`, `chunker_version` -> verify: unit
3. [x] Submissions adapter: 10-K/10-Q list (accession, filed, reportDate, primaryDocument) + fiscal year/period from companyfacts `fy`/`fp` per accession -> verify: unit + recorded fixture
4. [x] SEC HTML fetch (same allow-list, rate limit, disk cache) -> verify: unit with fake transport
5. [x] BGE-M3 embedder adapter (sentence-transformers, local) -> verify: unit fake + one integration
6. [x] pgvector chunk store: append-only table, filter-first exact dense + FTS OR leg, same filters, RRF -> verify: Postgres integration
7. [~] `filingcheck ingest-text` CLI -> smoke done; AAPL 15 filings / 1,515 chunks in 2m24s; full 41-company run started 16 Nov
8. [~] Reranker done (decorator, `RERANK_MODEL` switch); HyDE done 17 Nov (decorator + `eval-retrieval --hyde`); query rewrite not done -> ablation numbers in `docs/rag.md`
9. [x] `plain_rag` baseline verifier (no company filter, as_of only, registered, `--as-of` required)
10. [x] MCP server (filing_search, section_reader, xbrl_lookup; MCP 2.x, in-memory client) + LangGraph agent `filingcheck_agent` (numeric -> research loop -> guards), 6-step cap. Not done: `mcp-serve` stdio command for outside clients, per-claim spend cap in dollars
11. [ ] Qualitative claim set (100-150 hand-labelled, Deepak) -> eval all three systems
12. [ ] 8-K Exhibit 99.1 source

### Review (16 Nov)
- 380 tests, 98% coverage, `make check` green. New: filing text parser, chunker, filing list, HTML fetch + cache, BGE-M3 embedder, pgvector hybrid store (dense + FTS, RRF, filters on both legs), reranker decorator, `plain_rag` baseline, tools + MCP server, LangGraph agent with citation guards.
- Real data: AAPL 15 filings -> 1,515 chunks. Hybrid search finds the right risk-factor and MD&A passages; dense-only ranked Americas above Greater China, and the reranker fixes that case (integration test on the real model).
- Full 41-company index running (~5 chunks/s on MPS while other work runs, est. 4-6 h). Log: `data/logs/ingest_text_2026-11-16.json`.
- Not run yet (paid API, needs go-ahead): `plain_rag` and `filingcheck_agent` evals on the numeric sets; no qualitative claim set exists yet.

### 17 Nov (advisor review)
- [x] Retrieval eval run: product/plain, reranker on/off (`docs/rag.md`)
- [x] HyDE decorator, unit + smoke, eval run
- [x] Per-claim dollar cap in the agent (`MAX_COST_PER_CLAIM_USD`), `steps`/`tool_calls`/`cost_usd` logged
- [x] 19 silent Not Enough Info claims drafted (`silent_pilot_...`), hand-check CSV for Deepak
- [x] Ingest resumed in background (log `data/logs/ingest_text_2026-11-17.json`)
- [ ] Reranker miss diagnosis (parked by Deepak): compare per-claim ranks in the two 17 Nov files
- [ ] Hand-check the silent claims; then score `filingcheck_agent` and `plain_rag` on them
- [ ] 3-5 claim paid agent run (needs go-ahead)
- [x] Ported from RAG_dev: run-level `--max-usd` guard + projection, failure attribution buckets in eval results
- [ ] Not yet ported from RAG_dev: leaky-wording validator for generated gold claims, context line in the keyword index, answer cache (Sprint 4)
- [x] First paid agent run: 19 silent claims, $0.029, 0 false Supported, 3 false Refuted (guard gap measured)
- [ ] Fix false Refuted: prompt rule + quote-vs-claim check; rerun on silent set and 46 pilot
- [ ] Run `plain_rag` on the 19 silent claims


## 17 Nov (quote-vs-claim check)
- [x] Prompt rule (absence is not refutation) + Haiku quote check in guard, test-first; make check 441 pass.
- [x] Reran silent (19/19) and pilot (45/46, 1 refused_on_hit). Next: inspect that 1 row; run plain_rag on both sets for the comparison.
- [x] plain_rag baseline run on silent (19/19) and pilot (32/46); agent 45/46. Logged in docs/agent.md.
- [x] Inspected pilot refused_on_hit: agent said supported on a direction flip; quote check caught it (would be false Supported). Next: direction-flip prompt line, measure on perturbation=direction rows.
- [x] Opus 5.5 pre-check of the three sheets, advisor-reviewed, negative controls run (21/21 paraphrase, 4/4 valid silent). Oracle+Salesforce quotes truncated (extend span); Meta gold-6f1c14a6b9-s doubtful. Details in docs/decisions.md. Human sign-off still needed.
- [x] Fixed 5 pilot gold evidence spans; Opus pilot 46/46; v1 backups kept. Human sign-off still needed.
- [x] Retrieval re-run 19 Nov: product unchanged (R@8 80%); plain fell to 50% because index grew to 34 companies. Quote index size with plain numbers.

## 19 Nov: direction-flip fix + unsigned golden candidate set
1. [x] Prompt rule: cited quote/XBRL value in the opposite direction -> refuted, not supported (test first, red then green)
2. [x] Re-measure, same flags as 17 Nov: pilot 46/46 (was 45/46), silent 19/19, false Supported 0; gold-0a440dd100-r now Refuted 0.93 -> `docs/agent.md`
3. [x] Ingest state: 34/41 tickers indexed (116,309 chunks). Missing INTC, GE, NFLX, T, VZ, TSLA, F; DIS 1 filing; MCD has no 10-Ks. Both 16 and 17 Nov runs died on "Postgres connection refused".
4. [x] `build-goldset --with-numeric --exclude`: XBRL rows via `build_test_set` + `pick_numeric`, `validate_gold` against stores (chunk `has_span`, stored facts), nothing written on failure; unit + integration + smoke
5. [x] Built `data/testsets/gold/gold_candidates_seed2026_pc2_asof2026-11-03.*`: 252 rows (116 qualitative, 136 numeric), 34 companies, 0 validation problems, 0 pilot overlap. Signed: Deepak filled `label_correct` (252/252).
6. [x] Deepak signs the candidate CSV; only then call it gold (252/252)
7. [ ] Re-ingest missing tickers (background, see report); then extend the set to autos/telecom
   - [x] 19 Nov run: NFLX, T, VZ, TSLA, F, DIS indexed; INTC, GE, MCD 10-Ks gave 0 chunks with no error
   - [x] 20 Nov root cause: no "Item" heading line (cross-reference index filers) -> `split_sections` returned []; 0 chunks counted as success. Fixed test-first; 0-chunk filing now in `failed` + exit 1 (docs/decisions.md)
   - [x] 20 Nov re-ingest INTC (16 filings, 6,202 chunks), GE (16, 3,685), MCD (4 10-Ks, 1,163), 0 failed; log `data/logs/ingest_text_2026-11-20.json`. Index now 41 tickers, 635 filings, 150,268 chunks. INTC/GE (10-K and 10-Q) and MCD 10-K chunks are all `other` (no section boost)
   - [x] HON FY2024 10-K (0000773840-25-000010): ingested 20 Nov, 682 chunks (all `other`)
   - [ ] Optional: map cross-reference index to sections so INTC/GE/MCD 10-K chunks get section boosts
8. [ ] Plain-LLM baseline on the candidate set (not run: no live calls this round)
9. [x] Candidate-set evals (unsigned): agent 241/252, 2 false Supported (both numeric path: Merck product sales mapped to company revenue; Walmart causal clause ignored); plain_rag 126/252, 0 false Supported. $0.16 each.
10. [x] Numeric path scope guard: `SUB_SCOPE`/`CAUSAL` text screens abstain before extraction and hand off to research (test first; 0 of 12,316 numeric claims fire). Candidate 241 -> 245/252, false Supported 2 -> 0, numeric 136/136 unchanged; pilot 46/46, silent 19/19. $0.21 for the three runs. Correction: the Merck false Supported was a scope mismatch (product line vs company revenue), not a missing CIK filter as an earlier chat report said; the CIK filter works.
11. [x] Bare brand names: `scoped_metric` bare-metric check after company resolution + tightened CAUSAL (20 Nov, test first). Probe (pure function): 11/11 brand + 4/4 causal misses caught; 2 of 3 false catches gone (Meta "free cash flow" now abstains on purpose); 1 of 13,342 numeric rows newly abstains (DIS "Magic Kingdom's top line"); agent re-run identical (245/252, 46/46, 19/19, false Supported 0), $0.21.
12. [ ] Remaining scope gaps: qualifier after the metric ("cash, cash equivalents, and marketable securities", pilot gold-dc6bcb025e-r), "as <noun> outweighed" causes, name-based brands ("Disney+"), "net cash"/"net assets" pass as bare, company names with scope words trip the pre-LLM regex (171 SEC titles, none of ours). No eval row is a brand claim yet: add some when real articles arrive.

## 20 Nov: `filings` table (ingest bookkeeping)
1. [x] Unit red->green: `parse_hash` deterministic, changes on a one-sentence edit; decision table (new / skip / backfill-verify / stale / refresh / cache miss / audit) with `tests/fakes.py` store
2. [x] Adapter: `filings` table (`CREATE TABLE IF NOT EXISTS`, PK accession+chunker_version), `backfill_filings` (INSERT..SELECT from chunks, no embedding), `get_filing`, `stored_chunk_hashes`, `save_filing` (delete+insert+row in one transaction) -> verify: integration on `filingcheck_test` (idempotent schema, backfill, rollback keeps old chunks, n_chunks = rows)
3. [x] CLI `ingest-text --audit` (offline, no embedding, backfill only) and `--refresh` -> verify: smoke on recorded data incl. one-sentence edit -> stale -> --refresh
4. [x] `make check` green
5. [x] Real DB: snapshot chunks, audit (backfill), diff snapshot; HON 10-K via `ingest-text --tickers HON` only if it is the only missing filing
6. [x] Docs: rag.md, decisions.md
7. [ ] ORCL 10-Q 0001564590-23-003413 is stale (stored 229 chunks from an older parser, current parser gives 221, re-measured 20 Nov): decide whether to `ingest-text --tickers ORCL --refresh`

Review: deviations: hash covers `split_sections` output (not raw blocks); a 0-chunk filing is retried as new (nothing to delete), not `stale`; `--refresh` never replaces a filing with an empty parse; audit uses the normal (cached) fetcher, 0 cache files written during audits. Audit on the real index 636 listed / 636 rows after HON; 635 stamped, 1 stale (ORCL). Backfill created 635 rows, no embedding; chunk ids/hashes of all pre-existing chunks unchanged (md5 snapshot before/after). Logs: `data/logs/ingest_text_audit_2026-11-20*.json`, `ingest_text_hon_2026-11-20.json`.

## Accounts + landing page (10 Dec)
1. [x] `domain/accounts.py` (scrypt, session tokens, email check) -> verify: 10 unit tests
2. [x] `PostgresUserStore` (`users`, `sessions`) -> verify: 5 integration tests on `filingcheck_test`
3. [x] API `/v1/auth/signup|login|logout|me`, checks gated on session, per-user + login rate limits -> verify: 10 unit tests, smoke test on real app
4. [x] Web: landing `/`, `/login`, `/signup`, gated `/app`, cookie proxy routes -> verify: tsc + eslint clean, browser: signup -> /app -> check 200 -> sign out -> check 401 -> /app redirects to /login
5. [ ] Email verification and password reset (needs an email sender)
