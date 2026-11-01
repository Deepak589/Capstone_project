# Todo

## Sprint 1 (due 9 Nov)
- [x] Company resolver: unit, integration, decision. Smoke goes with `ingest` below.
- [x] Companyfacts adapter (`SecFactSource`) + XBRL normalizer: unit, integration, decision.
- [ ] Submissions adapter (filing list per company) → needed for filing text in sprint 3; only if time.
- [x] `FactRepository` (Postgres): integration tests against real Postgres (8), decision logged. Runs on host port 5433.
- [ ] `filingcheck ingest --ticker AAPL --dry-run`: smoke test (covers resolver + facts). Needs a fake/recorded fetcher, no network.
- [x] Test-set builder core (`application/build_test_set.py`, 10 unit tests, make check green).
- [x] Test-set builder: Postgres integration test, `build-testset` smoke, company list (`config/companies.txt`, 41 tickers), `ingest` CLI + smoke.
- [ ] Run the real `filingcheck ingest` (live SEC, ~41 requests) and check which tickers return few/no facts.
- [ ] `PlainLLMVerifier` baseline via `VerifierFactory`.
- [ ] Eval runner v0 (macro-F1, false-supported rate, result file with config + git hash).
- [ ] Report 1 + LinkedIn post (dataset stats, baseline numbers, AI-use note).

## Known gaps
- Q4 facts are not derived (10-Qs don't report Q4; Q4 = FY − 9M YTD). Add when a claim needs it.
- Cash flow items in 10-Qs are YTD only, so quarterly operating cash flow is missing until Q derivation exists.
