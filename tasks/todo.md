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
- [x] S2: paraphrase layer (`filingcheck paraphrase`, 15 Nov). Hand-check CSV still needs Deepak.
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
6. [ ] Deepak hand-checks `data/testsets/paraphrase/*.handcheck.csv` (55 rows, fill `label_still_correct`)

### Review
- Plain LLM on the same 542 claims: template FSR 5.4% (CI 3.2–7.6), F1 0.51; paraphrase FSR 5.4% (CI 3.2–7.8), F1 0.49. No real change: the plain LLM never relied on template wording. The set exists for the FilingCheck extractor, which is the part a template could flatter.
- 88/542 predictions (16%) flip between wordings of the same fact: the plain LLM's answers are wording-sensitive noise.
- Integration test not added: the command touches only files and the LLM port; the smoke test covers real file I/O through the CLI.

## Numeric verifier, lean (15 Nov)
1. [x] `domain/claim_text.py`: amount + precision parsing, rounding rule, quarter words (28 unit tests); paraphrase checker reuses it
2. [x] `application/check_numeric.py` `NumericVerifier` (`filingcheck`): text screens, 1 LLM extraction, code grounding, resolver, facts ≤ as_of, value/direction verdicts with XBRL citations, typed `NeiReason` (30 unit tests)
3. [x] Wiring: `FACTS_AS_OF` setting, factory entry (calls `create_schema()` first), `eval --as-of` required for filingcheck → factory unit, Postgres integration (oracle extractor reproduces every template label), CLI smoke; `make check` green, 304 tests, 98%
4. [x] Full evals (Haiku 5.5, as_of 2026-11-03) → `filingcheck/eval/results/2026-11-15_filingcheck_haiku_{template,paraphrase}_2.json`
5. [ ] Hand-check the paraphrase CSV (Deepak)
6. [ ] Prompt caching for the extraction system prompt (most of the ~1.5k input tokens per claim)
7. [ ] S3: RAG + agents (qualitative claims), 8-K source

### Review
- First full run: 0 false Supported, but loss claims abstained: the LLM writes "-$9.2 billion" for "a loss of $9.2 billion", which failed the verbatim check. Fix: amount and sign come from the text; the LLM copy only has to agree on digits (a dropped minus could otherwise make a sign error Supported). Rerun from cache.
- Results, same claims: FilingCheck false-supported 0% on both sets vs plain LLM 5.2% (template) / 5.4% (paraphrase). Macro-F1 1.00 / 0.99 vs 0.51 / 0.49. Every FilingCheck miss is an abstention.
- Template F1 1.00 is circular (claims made from the same XBRL facts): quote the paraphrase number. Real-article set (S4) is the honest test.
- Remaining paraphrase misses: single-letter tickers (F, T) the extractor doesn't resolve, one null metric. Safe abstentions.
- ~1,530 input + 83 output tokens per claim, 0 errors.
