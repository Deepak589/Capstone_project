# Todo

## Sprint 1 (due 9 Nov)
- [x] Company resolver: unit, integration, decision. Smoke goes with `ingest` below.
- [x] Companyfacts adapter (`SecFactSource`) + XBRL normalizer: unit, integration, decision.
- [ ] Submissions adapter (filing list per company) → needed for filing text in sprint 3; only if time.
- [x] `FactRepository` (Postgres): integration tests against real Postgres (8), decision logged. Runs on host port 5433.
- [ ] `filingcheck ingest --ticker AAPL --dry-run`: smoke test (covers resolver + facts). Needs a fake/recorded fetcher, no network.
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
- [ ] Commit, so result files carry a clean git hash (not `-dirty`).
- [ ] Set `LLM_TRAINING_CUTOFF` in `.env` (Sonnet 5.5 cutoff, from Anthropic docs) → needed for the before/after split.
- [ ] Full plain-LLM run on `seed42_limit2_asof2026-11-03` (562 claims, ~$1.30) with the cutoff set. Needs Deepak's go-ahead (paid API).
- [~] Report 1 + LinkedIn post drafted in `docs/reports/`; fill baseline numbers, cost per claim, AI-use note (Deepak's wording).
- [x] `RetryingLLM` decorator before a full 2,781-claim run.
- [x] Langfuse project + API keys in `.env`.

## Next sprints (from red-team review, see PLAN.md section 11)
- [ ] S2: recruit 3–5 reviewers for the timed test and fix dates (by 23 Nov). Start now: needs lead time.
- [ ] S2: claim extractor, period resolver + calculator (tests first), tool registry, numeric verdict path + guard chain, evidence-based confidence (PLAN.md Sprint 2).
- [ ] S2: real-claim set v1 (50–100 hand-labelled claims from articles, with `as_of`).
- [ ] S2: paraphrase layer for synthetic claims; evidence-based confidence; number tolerance rule.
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
