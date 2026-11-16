# Consolidated Review — PLAN.md

Date: 2026-11-09. Mode: consolidated report, all rubrics, no checkpoints. PLAN.md was not edited during the review.
Split: FeatureRange lines 1–148 (architecture, patterns, layout, retrieval); DetailedRange lines 149–333 (sprints, tests, production, security, eval validity).
Context given to reviewers: `CLAUDE.md`, `docs/decisions.md`, two saved pgvector pages in `egm_context/` (Stage 6 read PLAN.md alone).

| Stage | Reviewers | Report | Result |
|---|---|---|---|
| 5 Initial zoom out | zoom-out, inventive-catalyst | `zoom_out_report.md` | 0 🔴 · 14 🟡 · 11 🟢 |
| 6 Comprehension | comprehension | `comprehension_report.md` | 0 🔴 · 10 🟡 · 12 🟢 |
| 7 Critic (lines 1–148) | design, structural, style | `critic_report.md` | FAIL · 3 🔴 · 28 🟡 · 31 🟢 |
| 8 Intermediate zoom out | zoom-out | `intermediate_zoom_out_report.md` | 0 🔴 · 7 🟡 · 4 🟢 |
| 9 Implementation readiness (lines 149–333) | implementation-readiness, codebase-details, style | `implementation_readiness_report.md` | FAIL · 5 🔴 · 31 🟡 · 37 🟢 |

All 10 reviewers completed; none recorded as not run. Raw counts overlap heavily; the action list below is deduplicated.

## Bottom line

The plan's core is sound: ports and adapters, XBRL first, filter-first exact search, abstain over guessing. Two things are wrong with it:

1. **Lines 1–148 describe code that has since changed** (factory sketch, decorator names and order, repository files, Alembic timing), and section 5 designs Sprint 3 storage in more detail than it can yet justify. About 60 findings trace to five speculative retrieval features. Stage 8's advice is to **cut them, not harden them**.
2. **Sprint 2 starts now and is not buildable as written**: no file list, no defined way the numeric path runs before LangGraph, and open rules (tolerance, confidence, contract tests, labelling) that decide whether the sprint's results mean anything.

Three statements about existing code are false and are one-line fixes (A1–A3).

---

## 🔴 Blockers

| ID | Action | Lines | Effort |
|---|---|---|---|
| A1 | Smoke command: `--ticker` → `--tickers` (CLI rejects `--ticker`, exit 2). Verified in `filingcheck/__main__.py`. | 244 | one word |
| A2 | Replace `RateLimitedSource(CachedSource(...))` with the real stack: `RetryingFetcher` → `RateLimitedFetcher` → `CachedFetcher` → `SecHttpClient`. Verified in `adapters/sec/decorators.py`. | 33, 161 | one line |
| A3 | Replace `VerifierFactory` with `default_verifier_factory()` (`ProviderFactory[Verifier]`); say `PlainRAGVerifier` registers as `"plain_rag"`. Delete the code sketch at 49–69 and replace with one sentence on `ProviderFactory` + `Container` in `bootstrap.py`. | 29–30, 49–69, 165, 189 | small |
| A4 | Decide how the Sprint 2 numeric path runs before LangGraph: fixed code pipeline (extract → company → period → `xbrl_lookup` → calculator → verdict → guards) or LLM tool-use loop. Name the entry point and the `Verifier` key (e.g. `"full"`) so the eval runner can compare it with `plain_llm`. | 171–174, 180 | decision |
| A5 | Add a Sprint 2 file list: create / modify / tests for extractor, splitting, period resolver, calculator, tools, verdict path, confidence, guards, prompts, audit trail, real-claim and paraphrase data, red-team set. | 169–180 | medium |

Downgraded from Blocker to Major (per Stage 8 reasoning):
- **No "Alternatives considered" section** (DC-B1, SR-B1). Linking `docs/decisions.md` plus ≤5 one-line "rejected because" entries meets the need for a capstone plan. → B9.
- **`(accession, chunk_hash)` unique key** (SR-B2). A key-definition fix, not an architecture change. → B3.

---

## 🟡 Major

### Cut speculative retrieval features (one edit resolves many findings)

| ID | Action | Lines | Resolves |
|---|---|---|---|
| B1 | **Delete the HNSW path.** One line: unresolved company → Not Enough Info; cross-company search out of scope; add HNSW only if a broad-query use case appears. Removes the planner-picks-HNSW risk and the related test row. | 125–126, 141, 249 | ZO-M2, IC-M4, DC-M3, DC-M4, DC-N2, SR-M1, SR-N9 |
| B2 | **Drop on-demand ingest and the daily job.** Manual `filingcheck ingest` before evals and demos. Keep two cheap items: `ingest` bypasses or expires the cached submissions JSON, and retrieval filters `filed <= as_of` so evals stay reproducible. Note "latest-quarter claims need a fresh ingest" in section 11. | 132 | ZO-M3, IC-M5, SR-M7, DC-M10 |
| B3 | **Replace blue/green with "rebuild on change."** Key chunks on `(accession, chunker_version, chunk_index)`; `chunk_hash` and `embed_model` as plain columns; on a model change, drop vectors and re-embed. | 109–111, 130–131 | ZO-M1, SR-B2, DC-M5, IC-N2, DC-N9, ST-N11 |
| B4 | **Cut the relaxation ladder.** Hard filters: `cik`, form set, year set, `filed <= as_of`. Section becomes a rerank boost. Zero hits → Not Enough Info. Drop the relaxation-level metric (147). Leave `relaxation_ladder()` unwired or delete it. | 104, 106, 115–118, 147 | IC-M3, DC-M7, DC-M8, DC-M9, CO-M3, SR-M2, SR-M3, ST-M5, ST-N8, SR-N6 |
| B5 | **Minimal 8-K design.** Add `8-K` to the `forms` tuple in `filter_for_claim`; drop `source_kind` (duplicates `form`); 8-K fiscal period = latest period end before its filing date, from the company's XBRL period calendar. Skip `10-K/A` and `10-Q/A` at ingest; add a non-goal line. | 101, 103, 130, 184 | IC-M1, IC-M2, ZO-M4, CO-M4, DC-M6, IC-M6, IR-N6 |

### Sprint scope and cut order

| ID | Action | Lines | Resolves |
|---|---|---|---|
| B6 | **Rewrite the cut order.** (1) one chunker (section-aware, tables marked), drop the chunking ablation; (2) drop "single vs multi-agent"; (3) put S4 production hardening (background jobs, API keys, per-key rate limit, retention, redaction) ahead of the UI; (4) fallback rung "hybrid → keyword-only (Postgres FTS)", which still serves 8-K spans and PlainRAG. Say which S3 parts survive the cut. | 31, 182–199, 212, 274–277 | Z8-M6, ZO-M8, IR-M12, IC-M2 |
| B7 | **Sprint 4 done-when fallback:** "public URL (or local Docker demo, if deployment is cut)". | 196, 199 | S9ST-M1 |
| B8 | **Name the open choices with a decision date:** RAG_pipeline source path/commit/modules; UI (Streamlit vs React — CLAUDE.md says S4); cloud host; new dependencies (LangGraph, FastAPI + uvicorn, BGE-M3 runtime, pgvector bindings). | 186, 195–196, 212 | CD-M8, CD-M9, CD-M10, CO-M7, CO-M8, IR-N7 |

### Document frame

| ID | Action | Lines | Resolves |
|---|---|---|---|
| B9 | Add a one-paragraph problem statement and the five business questions (false-supported target < 5%), or link CLAUDE.md. Link `docs/decisions.md` from line 3. Add ≤5 "rejected because" lines (HNSW-first, semantic cache, dedicated vector DB, A2A, multi-agent). Add surviving risks (8-K period mapping, manual-ingest staleness, resolver errors behind "wrong-company = 0") to section 11. | 1–7, 37 | CO-M1, CO-M2, SR-M8, DC-M1, DC-B1, SR-B1, DC-M2, SR-M7, Z8-M7 |
| B10 | Mark built vs planned. Update stale status: decorators Done; cutoff split S1 (done); Alembic → "when the chunks table lands (S3)"; network allow-list already enforced by `SecHttpClient` (S3 tools reuse it); JSON logging partial (`request_context` never called). Drop "currently 100%". | 255, 265–271, 290, 319 | ST-M4, CD-M1–M4, S9ST-M3–M5, IR-M9, IR-N1, CD-N5, CD-N7, ZO-M7 |
| B11 | Fix code names in the layout: `adapters/sec/xbrl.py`, `PostgresFactRepository` in `adapters/storage/postgres.py`; add `domain/retrieval.py`, `domain/errors.py`, `tests/fakes.py`; drop `RunRepository` unless the audit trail needs it; drop Ollama. | 11, 27, 35, 64, 73–88 | ZO-M7, ZO-N2, ZO-N3, CD-M7, SR-N1, ST-N6, DC-N4 |
| B12 | Tool registry: an explicit tool list built in the `Container` and bound with LangGraph's tool mechanism; no `@tool` global registry. Define argument schema format (CIK, year range, metrics). | 32, 173, 266, 289 | ZO-M6, CO-M9, IR-M7, Z8-N3 |
| B13 | Domain dependency rule: "no vendor or network SDKs; Pydantic allowed." | 21 | ST-M3, SR-M6 |
| B14 | One API contract: `/v1/check`, `/v1/runs/{id}`, `/v1/health`; name the human-queue and job-status endpoints. | 194, 234, 251, 274–275 | CO-M6, CD-M6, S9ST-M6, IR-N4 |
| B15 | Remove "news articles" as an injection source, or say where news enters and how it fits the SEC-only allow-list. Align CLAUDE.md (A2A and news fetcher). | 283 | CO-M5, ZO-N5, S9ST-M7 |

### Sprint 2 rules that decide whether results mean anything

| ID | Action | Lines | Resolves |
|---|---|---|---|
| B16 | **Tolerance vs hard negatives:** tolerance per hedge word strictly below the 2% hard-negative margin; drop or re-label paraphrases whose rounding erases the perturbation (incl. dropped "diluted"); name the paraphrase model; freeze output with SHA-256; define the 10% hand-check sample. | 164, 178, 179 | IR-M3 |
| B17 | **Done criterion:** name Haiku 5.5 and the baseline file (`2026-11-08_plain_llm_haiku_full.json`); add a coverage or macro-F1 floor so abstaining can't win; state the comparison rule (e.g. non-overlapping 95% CIs); reference the < 5% target. | 180 | IR-M5, S9ST-M8 |
| B18 | **Periods:** pick Q4/YTD/TTM handling (derive Q4 = FY − Q1–Q3, keep YTD, or Not Enough Info). List calculator formulas with input metrics; say what out-of-scope metrics get. | 172 | IR-M1, IR-M2 |
| B19 | **Confidence:** S2 score function and starting threshold; schedule the company-split calibration set for conformal risk control (decisions 2026-11-02). Remove "relaxation level" from S2 inputs. | 176 | IR-M4, CO-N1 |
| B20 | **Contract tests:** list the shared `Verifier` assertions; mark which apply only to the full system (plain LLM has no citations). Follow `tests/unit/contract/test_llm_port.py`; add `FakeVerifier`. | 43, 175 | IR-M6, DC-N7, CD-N8 |
| B21 | **Real-claim set protocol:** gold source of truth, non-GAAP before 8-Ks, restated values, file format/location, who labels, disagreement rule, extractor or pre-split. Say whether final-test articles are held out. | 177, 203, 314, 321 | IR-M8, IR-N9, CO-M10 |
| B22 | **Red-team set:** size, location, format, labelling, definition of attack success; add to the S2 list. | 298 | IR-M10, CO-N4 |
| B23 | **Test table:** add S2 rows (extractor, splitting, tools, confidence, tolerance, prompt versioning, audit trail, builders, defences 1–3); "three layers = unit, integration, smoke; pure functions exempt from integration/smoke"; replace "exhaustive cases" with named cases (Apple FY ends late Sep; growth across a loss; division by zero). | 216, 240–251 | IR-M11, S9ST-M2, CO-N2, ZO-N6 |
| B24 | **Audit trail and prompt versioning:** table columns, writer, retention link; prompt path, id format, where it's recorded in eval JSON. | 272–273, 277 | IR-M9 |
| B25 | **Filing HTML fetch:** add a text-fetch port (or extend `JsonFetcher`) that reuses the `build_sec_fetcher` retry / rate-limit / cache stack. Needed before S3. | 184–185 | CD-M5 |

### Retrieval accuracy (keep after cuts)

| ID | Action | Lines | Resolves |
|---|---|---|---|
| B26 | Fix `ts_rank_cd` text (no IDF, no TF saturation); add a tokenisation test that "391,035" and "Item 1A" match under the `english` parser; note `pg_search` needs an image change; give a measurable swap trigger. | 120 | DC-M12, ST-M6, IC-N3, SR-N7, CO-N8 |
| B27 | Reword "wrong-company = 0" as "given correct resolution; any non-zero value is a resolver error"; define wrong-period rate; label "300k chunks" as an estimate or derive it; "designed for no downtime" → drop with B3. | 124, 131, 145 | ST-M7, ST-M8, DC-N1, SR-N8 |

---

## 🟢 Nits (batch in one editing pass)

- Unlinked references: "the proposal" (3), "security row 8" (133) → path or "section 9, row 8". (SR-N10, DC-N8, ST-N12)
- Section 0/setup accuracy: uv not "uv or pip" (153); compose also runs Redis and `langfuse-db` (154, 157); full `.env.example` list (156); Redis LLM cache absent from diagram. (CD-N1–N3, IR-N3, ZO-N4)
- CI enforces 85% only on unit tests; `make cov` covers all layers (157, 256). (CD-N4)
- Company count: use 41 (163, 320); "about 10 metrics" → "10" (162); perturbation list incomplete (164); name the three claim sets (314). (S9ST-N7–N10, CO-N5)
- "Perturbation strategies" are private functions, not Strategy classes (164, 31). (CD-N6)
- `filingcheck check fixture.txt` command and fixture location undefined (248). (IR-N5)
- Reviewer-test recruitment by 23 Nov missing from S2 checklist (204). (IR-N8)
- Row 6 "S3 / S4" caps split unstated (292). (IR-N11)
- "Every verdict has a citation" → "every Supported/Refuted verdict" (303). (CO-N11)
- Wording: "just", "simply", "plug in", appeals to convention, aphorisms, "is enough for grading", subjective "no business value", second person, contractions, British/American spelling mix. (ST-N1–N5, ST-N12, S9ST-N1–N6, S9ST-N14–N15)
- Diagram legend; code-fence info strings; move "Sketch" out of SOLID (or delete per A3). (ST-N3, SR-N3, SR-N4)
- `retrieval.mode=hybrid` vs `hybrid_rrf` (29 vs 31). (DC-N6)
- Expand "A2A" (198); `LabelledClaim` undefined (315). (CO-N6, CO-N12)
- Sources: prefer owasp.org and the pgvector README over vendor blogs and mirrors (326–331). (S9ST-N16, IR-N12)
- SEC decorator order (cache outside rate limit) is a code change — record in `docs/decisions.md` if adopted, not PLAN. (IC-N1, CO-N7)

---

## Rejected as scope creep (Stage 8)

Separate `chunk_embeddings` table; blue/green; ingest job queue and "pending ingest" state; negative cache with TTL; earnings-date polling; Redis shared rate limit; planner pinning, EXPLAIN tests, materialized CTE; form families; per-section amendment tie-break; relevance-triggered relaxation; passing relaxation level to guards; Exhibit 99.1 table-to-Fact parser with non-GAAP normaliser; partitioning trigger; full alternatives section; separate risks section.

---

## Suggested order

1. **Today (≈15 min):** A1, A2, A3, B10 — false or stale statements about built code.
2. **Before Sprint 2 code (decisions):** A4, A5, B16, B17, B18, B19, B20, B23. These decide whether report 2's numbers are valid.
3. **Before Sprint 3:** B1–B6, B25, B26 — the retrieval cuts and cut order.
4. **Any time:** B7–B9, B11–B15, B21, B22, B24, B27, nits.

---

## Traceability matrix

| Raw finding | Action |
|---|---|
| CD-B3 | A1 |
| CD-B1, ST-M2, SR-M5, CO-N7, ZO-N3 | A2 |
| CD-B2, ZO-M5, DC-M11, SR-M4, ST-M1, IR-N2, Z8-N2 | A3 |
| IR-B2 | A4 |
| IR-B1, CD-M7 | A5 |
| ZO-M2, IC-M4, DC-M3, DC-M4, DC-N2, SR-M1, SR-N9, Z8-M1 | B1 |
| ZO-M3, IC-M5, SR-M7 (ingest), DC-M10, Z8-M2 | B2 |
| ZO-M1, SR-B2, DC-M5, IC-N2, DC-N9, ST-N11, Z8-M3 | B3 |
| IC-M3, DC-M7, DC-M8, DC-M9, CO-M3, SR-M2, SR-M3, ST-M5, ST-N8, ST-N9, SR-N6, DC-N3, Z8-M4 | B4 |
| IC-M1, IC-M2, ZO-M4, CO-M4, DC-M6, IC-M6, IR-N6, SR-N5, Z8-M5 | B5 |
| Z8-M6, ZO-M8, IR-M12 | B6 |
| S9ST-M1 | B7 |
| CD-M8, CD-M9, CD-M10, CO-M7, CO-M8, IR-N7, S9ST-N12 | B8 |
| CO-M1, CO-M2, SR-M8, DC-M1, DC-B1, SR-B1, DC-M2, SR-M7, Z8-M7, ZO-N1, ST-N1 | B9 |
| ST-M4, CD-M1, CD-M2, CD-M3, CD-M4, S9ST-M3, S9ST-M4, S9ST-M5, IR-M9 (Alembic), IR-N1, IR-N10, CD-N5, CD-N7, S9ST-N4, S9ST-N11, ZO-M7, ZO-N7, CO-N10, CO-N9 | B10 |
| ZO-M7, ZO-N2, ZO-N3, CD-M7, SR-N1, SR-N2, ST-N6, DC-N4, Z8-N4 | B11 |
| ZO-M6, CO-M9, IR-M7, Z8-N3 | B12 |
| ST-M3, SR-M6, DC-N5 | B13 |
| CO-M6, CD-M6, S9ST-M6, IR-N4 | B14 |
| CO-M5, ZO-N5, S9ST-M7 | B15 |
| IR-M3 | B16 |
| IR-M5, S9ST-M8 | B17 |
| IR-M1, IR-M2 | B18 |
| IR-M4, CO-N1 | B19 |
| IR-M6, DC-N7, CD-N8 | B20 |
| IR-M8, IR-N9, CO-M10 | B21 |
| IR-M10, CO-N4 | B22 |
| IR-M11, S9ST-M2, CO-N2, ZO-N6, CO-N3 | B23 |
| IR-M9 (audit trail, prompts) | B24 |
| CD-M5 | B25 |
| DC-M12, ST-M6, IC-N3, SR-N7, CO-N8 | B26 |
| ST-M7, ST-M8, DC-N1, SR-N8 | B27 |
| S9ST-M9 | Nit (move 8-K justification to decisions.md; soften "1–5 weeks", "most non-GAAP") |
| IC-N1 | Nit (decisions.md, not PLAN) |
| IC-N4, ZO-N4 | A3, B10, Nits |
| All remaining ST-N*, S9ST-N*, CD-N*, IR-N*, CO-N*, SR-N*, DC-N* | Nits section |

Prefixes: ZO = Stage 5 zoom-out; IC = inventive catalyst; CO = comprehension; DC = design critic; SR = structural; ST = Stage 7 style; Z8 = Stage 8 zoom-out; IR = implementation readiness; CD = codebase details; S9ST = Stage 9 style.
