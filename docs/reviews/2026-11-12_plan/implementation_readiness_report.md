# Stage 9: Implementation Readiness Test — PLAN.md (DetailedRange, lines 149–333)

Reviewers: egm-implementation-readiness (completed), egm-codebase-details (completed), egm-style (completed). Standard: implementation-readiness-standard (readiness, codebase details). Context: `CLAUDE.md`, `docs/decisions.md` (+ pgvector pages for readiness).

**Verdict: FAIL.** 5 Blockers, 31 Majors, 37 Nits before deduplication.

## Deduplicated headline issues

| # | Issue | Severity | Raised by |
|---|---|---|---|
| 1 | Smoke command `--ticker` is wrong; CLI flag is `--tickers` (L244) — verified | 🔴 | CD-B3 |
| 2 | SEC decorator names/order wrong: `RateLimitedSource(CachedSource(...))` vs real `RetryingFetcher`→`RateLimitedFetcher`→`CachedFetcher` (L161) — verified | 🔴 | CD-B1 |
| 3 | `VerifierFactory` doesn't exist; it's `default_verifier_factory()` / `ProviderFactory` (L165, L189) | 🔴 | CD-B2, IR-N2 |
| 4 | Sprint 2 has no file list (create / modify / tests) | 🔴 | IR-B1, CD-M7 |
| 5 | Sprint 2 numeric verdict path undefined: who calls the tools before LangGraph lands in S3; entry point; `Verifier` key | 🔴 | IR-B2 |
| 6 | Stale status rows: decorators done, cutoff split done, Alembic deferred not S1, allow-list already enforced, JSON logging only partial | 🟡 | CD-M1–M4, S9ST-M3–M5, IR-M9, IR-N1, CD-N7 |
| 7 | Tolerance rule / paraphrase rounding can flip hard-negative gold labels | 🟡 | IR-M3 |
| 8 | Done criterion (L180) gameable by abstaining; no comparison rule, model or baseline file | 🟡 | IR-M5, S9ST-M8 |
| 9 | Period resolver can't do Q4/YTD/TTM given normaliser drops YTD | 🟡 | IR-M1 |
| 10 | Calculator formulas and metric mapping undefined | 🟡 | IR-M2 |
| 11 | Confidence score and calibration split unscheduled | 🟡 | IR-M4 |
| 12 | Verifier contract assertions unspecified | 🟡 | IR-M6 |
| 13 | Real-claim labelling protocol missing | 🟡 | IR-M8 |
| 14 | Red-team set undefined but a metric from report 2 | 🟡 | IR-M10 |
| 15 | Test table lacks S2 rows; "three layers" vs "n/a" | 🟡 | IR-M11, S9ST-M2 |
| 16 | No way to fetch filing HTML (only `JsonFetcher`) | 🟡 | CD-M5 |
| 17 | New dependencies unnamed (LangGraph, FastAPI, BGE-M3 runtime, pgvector bindings, UI) | 🟡 | CD-M8 |
| 18 | API paths inconsistent; human-queue and job-status endpoints unnamed | 🟡 | CD-M6, S9ST-M6, IR-N4 |
| 19 | "News articles" injection source vs SEC-only allow-list | 🟡 | S9ST-M7 |
| 20 | Cut order vs 8-K must-ship; S4 "done when" needs public URL that can be cut | 🟡 | IR-M12, S9ST-M1 |
| 21 | RAG_pipeline source, UI choice, cloud host unchosen | 🟡 | CD-M9, CD-M10, IR-N7 |

Full per-reviewer findings follow.

---

## Implementation Readiness (egm-implementation-readiness) — completed. Verdict: FAIL for Sprint 2. 2 Blockers, 12 Majors, 12 Nits.

Reviewer read the plan and context only, not source code. Sprints 3–4 gaps flagged only where they will block later.

### 🔴 Blocker

- **IR-B1. Lines 169–180: Sprint 2 has no file boundary.** No target path for: claim extractor, claim splitting, period resolver, calculator, tool registry and its 4 tools, numeric verdict path, contract tests, confidence scoring, real-claim set, paraphrase layer, tolerance rule, prompt files (L272), audit-trail store (L273), red-team set (L298), and their tests. Fix: per-bullet "Files" list (create / modify / tests).
- **IR-B2. Lines 171–174: how the Sprint 2 numeric verdict path runs is undefined.** The LangGraph graph arrives in S3 (L188), so who calls the tools in S2? An LLM tool-use loop, or a fixed code pipeline (extract → resolve company → resolve period → `xbrl_lookup` → calculator → verdict → guards)? Also open: the application entry point, how it becomes a `Verifier` the eval runner can run next to `PlainLLMVerifier`, and its factory key (`"full"`?). The Done criterion (L180) depends on this.

### 🟡 Major

- **IR-M1. L172 vs decisions 2026-10-31:** the normaliser drops YTD values and doesn't derive Q4; TTM needs Q4. Pick: derive Q4 = FY − Q1–Q3 (citing several facts), keep YTD, or answer Not Enough Info.
- **IR-M2. L172:** "margins, ratios" undefined; the 10 metrics (L162) lack gross profit / cost of revenue. List formulas with input metrics; say what out-of-scope metrics get; say how free text maps to the `Metric` enum.
- **IR-M3. L179 vs L164, L178:** tolerance can mislabel hard negatives. Hard negatives are 2–3% off; if "about" tolerance or paraphrase rounding reaches 2%, a Refuted gold claim becomes Supported in fact. A paraphrase dropping "diluted" undoes a basic/diluted swap. Fix in PLAN: tolerance per hedge word strictly below 2%; drop or re-label paraphrases whose rounding erases the perturbation; name the paraphrase model, freeze output with SHA-256, define the 10% hand-check sample.
- **IR-M4. L176:** confidence score has no formula, weights or default threshold; "relaxation level" doesn't exist in S2; decisions 2026-11-02 says conformal risk control on a company-split calibration set, which the plan doesn't schedule.
- **IR-M5. L180:** Done criterion can be gamed by abstaining. No coverage or macro-F1 floor; no statistical test; no named model (decisions 2026-11-07: Sonnet and Haiku not comparable — name Haiku 5.5 and the baseline result file); CLAUDE.md's <5% target not referenced.
- **IR-M6. L175:** Verifier contract assertions unspecified. Plain LLM has no citations, so "Supported needs a citation" would fail it. List assertions (label in enum, confidence in [0,1], errors returned as `Prediction`, `blind()` input only) and mark full-system-only ones.
- **IR-M7. L173 vs L266:** tool registry vs "no global registry state". Say the registry is an instance built in `bootstrap.py`; define tool-spec and argument schema format (L289).
- **IR-M8. L177, L314, L321:** real-claim set has no labelling protocol: source of truth, non-GAAP handling before 8-Ks arrive, restated values, file format/location, who labels and how disagreements settle, whether sentences go through the extractor.
- **IR-M9. L271–273:** Alembic still "S1" on the day S1 ends vs decisions' deferral; the S2 audit trail would be the second table but has no schema, repository, retention link (L277) or meaning before an API exists. Define prompt versioning (path, id format, where recorded in eval JSON).
- **IR-M10. L298:** red-team set "from Sprint 2" has no size, location, format, labelling or definition of attack success, yet is a metric from report 2.
- **IR-M11. L216, L240–251:** test table has no rows for extractor, splitting, tools, confidence, tolerance, prompt versioning, audit trail, paraphrase/real-claim builders, defences 1–3. "n/a" vs "all three layers". "Exhaustive cases" isn't a list — name cases (Apple FY ending Sep 28 vs calendar year; growth across a loss; division by zero).
- **IR-M12. L212:** cut order ambiguous — qualitative claims cuttable but 8-K source always ships, and 8-K figures are text spans needing the retrieval stack. Say which S3 parts survive. CLAUDE.md L95 still lists A2A first.

### 🟢 Nit

- **IR-N1. L270, L319:** stale statuses (decorators, cutoff split done).
- **IR-N2. L165:** `VerifierFactory` → `ProviderFactory` + `Container`.
- **IR-N3. L154, L156:** Redis missing from compose line; `REDIS_URL`, `LLM_TRAINING_CUTOFF` missing from `.env.example` list.
- **IR-N4. L194, 234, 251, 275:** `/check` vs `/v1/...`; human-queue endpoint unspecified.
- **IR-N5. L248:** `filingcheck check fixture.txt` command and fixture location undefined.
- **IR-N6. L184:** `source_kind` not in section 5 metadata table; non-GAAP metrics have no `Metric` representation.
- **IR-N7. L186, L195–196:** RAG_pipeline source, UI choice, cloud host unchosen — schedule the decisions.
- **IR-N8. L204:** recruiting reviewer-test participants by 23 Nov is an S2 deadline missing from the S2 checklist.
- **IR-N9. L203 vs L177:** relation of the 20–30 final-test articles to the 50–100-claim real set unclear (same or held out?).
- **IR-N10. L255:** "(currently 100%)" will go stale.
- **IR-N11. L292:** row 6 "S3 / S4" doesn't say which caps land when.
- **IR-N12. L326–329, 331:** secondary sources (vendor OWASP summaries, pgEdge mirrors at mixed versions, npm package docs).

---

## Codebase Details (egm-codebase-details, implementation-readiness-standard) — completed. Verdict: does not meet the standard. 3 Blockers, 10 Majors, 9 Nits.

### 🔴 Blocker (plan states something false about existing code)

- **CD-B1. L161: SEC decorator names and order wrong.** Plan: `RateLimitedSource(CachedSource(...))`. Real: `RetryingFetcher`, `RateLimitedFetcher`, `CachedFetcher` (`adapters/sec/decorators.py:25,55,92`), nested retry → rate limit → disk cache → `SecHttpClient` (`bootstrap.py:136-157`; `docs/decisions.md:18`). Retry layer omitted.
- **CD-B2. L165 (and L189): `VerifierFactory` does not exist.** Verifiers come from `default_verifier_factory()` returning `ProviderFactory[Verifier]` (`bootstrap.py:26-45,129-133`); class-level factories were replaced (`docs/decisions.md:15`). L189 should say `PlainRAGVerifier` registers as `"plain_rag"` in `default_verifier_factory()`.
- **CD-B3. L244: ingest smoke command fails.** Plan: `filingcheck ingest --ticker AAPL --dry-run`. CLI flag is `--tickers` (`__main__.py:160`; `tests/smoke/test_cli_data.py:30`). argparse exits 2, so "exits 0" fails.

### 🟡 Major

- **CD-M1. L271:** Alembic "S1" but deferred and not built (`docs/decisions.md:24`; schema via `CREATE TABLE IF NOT EXISTS` in `adapters/storage/postgres.py:20,71`; not in `pyproject.toml`). Move to the sprint adding the second table (S2 audit trail L273 or S3 chunks) and say which.
- **CD-M2. L270:** retry/rate-limit/cache decorators exist for SEC and LLM (`RetryingLLM`, `CachedLLM`, `TracedLLM`, `adapters/llm/decorators.py:26,65,118`). Mark Done.
- **CD-M3. L267:** "Structured JSON logging with request IDs: Done" half true. `JsonFormatter` and `request_context()` exist (`observability.py:17,25`) but nothing calls `request_context`; every log line has `"request_id": null`. Mark partial; say which entry point sets the ID.
- **CD-M4. L290:** network allow-list listed as S3 but already enforced: `SecHttpClient` refuses hosts outside `ALLOWED_HOSTS` and disables redirects (`adapters/sec/http_client.py:12,32,36-38`). Require S3 tools to reuse it.
- **CD-M5. L184–185: no way to fetch filing HTML.** Only port is `JsonFetcher.get_json()` (`domain/ports.py:37-40`); client parses every response as JSON (`http_client.py:51`). 10-K/10-Q/EX-99.1 are HTML/iXBRL. Decide: new text-fetcher port or extend existing, reusing the `build_sec_fetcher` stack.
- **CD-M6. L194 vs 234, 251, 274–275:** API paths disagree; job "status endpoint" (L274) and human review queue (L194) have no paths.
- **CD-M7. L149–212: no file list marked create/modify/delete.** Earlier-section paths mismatch repo: `xbrl_normalizer.py` → `adapters/sec/xbrl.py`; `repositories.py` → `PostgresFactRepository` in `adapters/storage/postgres.py:57`. `RunRepository` location unstated.
- **CD-M8. L171–198: new dependencies never named.** `pyproject.toml:8-16` has pydantic, pydantic-settings, httpx, anthropic, psycopg, redis, langfuse<3. Needed but unnamed: LangGraph, FastAPI + uvicorn, BGE-M3 runtime (sentence-transformers or FlagEmbedding), pgvector Python bindings, maybe Alembic, Streamlit or React.
- **CD-M9. L186:** "ported from RAG_pipeline" — no repo path, commit or module list.
- **CD-M10. L196, L212:** cloud host unnamed; UI undecided (React vs Streamlit vs CLAUDE.md "decide in sprint 4").

### 🟢 Nit

- **CD-N1. L153:** "uv or pip" — repo uses uv (`Makefile:4`, `ci.yml:9-10`).
- **CD-N2. L154, L157:** compose also starts Redis and a separate `langfuse-db` (`docker-compose.yml:15-35`).
- **CD-N3. L156:** `.env.example` also has `SEC_MAX_RPS`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_TRAINING_CUTOFF`, `REDIS_URL`, `LANGFUSE_HOST`.
- **CD-N4. L157, L256:** CI doesn't run `make`; the 85% floor is enforced in CI only on the unit layer (`ci.yml:21`), while `make cov` covers all layers (`Makefile:27`).
- **CD-N5. L255:** "domain/ currently 100%" unverifiable without a coverage report.
- **CD-N6. L164, L31:** "perturbation strategies" are private functions (`_value_claim`, `_direction_claim`, `_hard_negative`, `application/build_test_set.py:87-157`), not Strategy classes.
- **CD-N7. L319:** cutoff split built (`eval/runner.py:55-69`; `__main__.py:120,182`); mark "S1 (done)".
- **CD-N8. L175:** shared Verifier contract tests should follow `tests/unit/contract/test_llm_port.py` and `tests/fakes.py`; no `FakeVerifier` or fake retriever exists yet.
- **CD-N9. L233:** integration tests also use Redis (`tests/integration/cache/test_redis_llm_cache.py`; CI Redis service `ci.yml:36-43`).

### Verified accurate

L265 error hierarchy (`domain/errors.py`); L266 factory instances + `Container` (`bootstrap.py:160-174`); L268 `health` command (`__main__.py:33`); L269 SDK `max_retries=0` (`bootstrap.py:58`), config timeouts; L238 auto-marking by folder (`tests/conftest.py:19-24`); L235 `make test-live`; L304 mypy strict on `filingcheck.domain.*`; L315 `blind()` strips gold fields (`eval/metrics.py:83-87`); L320 bootstrap intervals (`eval/runner.py:76-78`); L322 "net loss of" wording (`build_test_set.py:41`).

---

## Style (egm-style) — completed. 0 Blockers, 9 Majors, 16 Nits.

No style standard supplied; audited against the persona's own checks. Most Majors are self-contradictions or stale status.

### 🟡 Major

- **S9ST-M1. Lines 196, 199, 212:** Sprint 4 "Done when: a public URL accepts a draft" can never be met if the cut order drops cloud deployment. Add fallback: "public URL (or local Docker demo, if deployment is cut)".
- **S9ST-M2. Lines 216, 247:** "all three layers" vs calculator/period resolver "n/a" for integration/smoke; six layers in the table (229–236). Name the three and state the pure-function exemption.
- **S9ST-M3. Line 271:** Alembic "S1" vs decisions (2026-10-31: none until a second table; 2026-11-01: second tables in S3). Change to S3.
- **S9ST-M4. Line 270:** retry/rate-limit/cache decorators marked "S1" but built and tested per decisions (2026-10-31, 2026-11-03). Mark Done.
- **S9ST-M5. Lines 265–269:** "Structured JSON logging with request IDs" and "CLI `health` command" marked Done without evidence; "DI container" vs decisions' `Container`. Cite module/test or align names.
- **S9ST-M6. Lines 194, 234, 251, 275:** `/check` vs `/v1/check`; line 194 should list `/v1/health` (smoke tests depend on it).
- **S9ST-M7. Line 283 vs 290, 294:** "news articles" as untrusted retrieved input vs sec.gov-only allow-list and EDGAR-only index. Say where articles enter or drop the phrase.
- **S9ST-M8. Line 180:** "beating the plain LLM on false-supported rate" has no comparison rule given bootstrap intervals (line 166): lower point estimate or non-overlapping CIs?
- **S9ST-M9. Line 184:** "1–5 weeks before the 10-Q/10-K" and "most headline numbers are non-GAAP" unsourced (decisions only says "by weeks"); justification sentence belongs in decisions.md (2026-11-02 entry), not the task list.

### 🟢 Nit

- **S9ST-N1. Line 196:** "is enough for grading" — cite the course sheet or drop.
- **S9ST-N2. Lines 198, 261, 279:** subjective judgements ("no business or grading value", "separate a real application from a script").
- **S9ST-N3. Line 257:** "A test without a meaningful assertion is worse than no test" — aphorism; make checkable ("every test asserts on an output or side effect").
- **S9ST-N4. Line 255:** "(currently 100%)" undated snapshot.
- **S9ST-N5. Line 238:** "just works" → "selects them".
- **S9ST-N6. Line 166:** "simply" filler; five deliverables packed into one bullet — split.
- **S9ST-N7. Line 162:** "about 10 core metrics" followed by exactly 10.
- **S9ST-N8. Lines 163, 320:** "30 to 50" and "~40" companies vs fixed scope of 41 (decisions 2026-11-01, 2026-11-03).
- **S9ST-N9. Line 164:** perturbation list omits wrong-period and direction (decisions 2026-11-01).
- **S9ST-N10. Line 314:** "all three side by side" — name the three sets.
- **S9ST-N11. Line 319:** training-cutoff split "S1" without "(done)"; decisions 2026-11-03 records it implemented.
- **S9ST-N12. Lines 195, 212:** UI technology named inconsistently; CLAUDE.md says decided in S4. One place.
- **S9ST-N13. Line 153:** "(uv or pip)" in a finished sprint — record the choice.
- **S9ST-N14. Lines 234, 296, 310:** time-relative/informal wording ("now … later", "whatever gets past the rest", "good-looking numbers").
- **S9ST-N15. Lines 305, 306:** line 305 repeats section 7; "one line per design choice" → "one entry".
- **S9ST-N16. Lines 326–329:** OWASP cited via vendor blogs, not owasp.org; pgvector links on a third-party mirror at two versions.

Out of range: CLAUDE.md lines 95, 97 still list A2A, which PLAN line 198 and decisions (2026-11-02) drop.
