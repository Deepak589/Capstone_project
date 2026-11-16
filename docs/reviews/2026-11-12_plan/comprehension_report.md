# Stage 6: Comprehension Test — PLAN.md

Reviewer: egm-comprehension (completed). Read PLAN.md alone (lines 1–334), no context files, no standard.
FeatureRange 1–148, DetailedRange 149–333. Result: no Blockers (both ranges could be paraphrased), 10 Majors, 12 Nits.

## Paraphrase

### What this proposes
FilingCheck is a system that checks the financial claims in a draft document, for example "revenue grew 6% to about $95B". It extracts each claim from the draft, finds the right company and fiscal period, and checks the claim against SEC data. The data comes from structured XBRL facts, 10-K/10-Q filing text and, from Sprint 3, 8-K earnings releases. Each claim gets a verdict of Supported, Refuted or Not Enough Info, with a citation. A chain of guards downgrades any verdict that lacks a citation, a period match or enough confidence. Uncertain claims go to a human reviewer.

The build runs in sprints from 28 Oct 2026 to 18 Jan 2027. Each sprint has a progress report:
- S1: data and benchmark
- S2: numeric checking
- S3: retrieval and agents
- S4: API, UI and deployment
- After S4: a final report and a presentation

The full system is measured against two baselines, a plain LLM and plain RAG. The main metrics are the false-supported rate and macro-F1, each with a bootstrap interval. They are reported on synthetic, paraphrased and real claim sets. Test-first development, security defences mapped to the OWASP LLM Top 10, and evaluation-validity safeguards are mandatory.

### How the existing system works, per this document
The code uses ports and adapters. A pure domain (models, calculator, period logic, guards) depends only on Protocol ports. Adapters wrap SEC EDGAR/XBRL, Anthropic/Ollama, BGE-M3, pgvector/Postgres and Langfuse. `bootstrap.py` is the only place that wires concrete objects, using factories and decorators for retry, tracing, caching and rate limiting.

Retrieval stores rich metadata on every chunk. Before search, it hard-filters by CIK, form and a fiscal-year set. It then runs exact vector search over that small filtered set, with HNSW reserved for broad queries. The dense and keyword legs get the same filters and are fused with RRF. When too few results come back, filters loosen one step at a time, but CIK is never dropped. The index is append-only. Re-embedding happens only when chunker or model code changes, and model changes use a blue/green swap.

As of now:
- Sprint 0 and most of Sprint 1 are done: the SEC client, the XBRL normaliser, the test-set builder, the PlainLLM baseline and eval runner v0.
- Several production items are done: the error hierarchy, logging, CLI health command and config-driven timeouts.
- Several evaluation-validity fixes are done: blind claims, hard negatives, `as_of` snapshots, bootstrap intervals and loss wording.

## Findings

### 🟡 Major

- **CO-M1. Lines 1–7.** The document never says what FilingCheck is for: what a "draft" is, who the user or "reviewer" is, or what problem is solved. The product has to be inferred from scattered words (lines 7, 30, 194, 132, 195). Line 3 defers to "the proposal", which is not linked.
- **CO-M2. Lines 30, 205, 206.** "Business question 3", "business question 4" and "the five business questions" are cited but never listed. They are the plan's success criteria; list them inline or link them.
- **CO-M3. Lines 104, 115, 118.** Filter semantics contradict each other. Line 104 marks `fiscal_year`/`fiscal_period` as "Hard filter"; line 115 lists only `cik`, `form` and the fiscal year set as hard; the relaxation ladder (118) "widens the years" and "drops the fiscal period". So "hard" can't mean "never relaxed" (only `cik` is, line 99), and no other meaning is given. Unclear whether `fiscal_period` is filtered at all.
- **CO-M4. Line 184 vs 95–111, 115.** Sprint 3 adds 8-K Exhibit 99.1 chunks and a `source_kind` field "on every chunk", but `source_kind` is not in the section 5 metadata table, `form` is a hard filter with values `10-K`/`10-Q`, and line 133 says the index holds only 10-K/10-Q EDGAR content. Update section 5 or state the gap as open.
- **CO-M5. Line 283 vs 133, 294.** Section 9 names "retrieved text, especially news articles" as an injection source, but nothing describes ingesting news. Either a news source is missing from the design or line 283 is wrong.
- **CO-M6. Line 194 vs 234, 251, 275.** Sprint 4 defines `POST /check` and `GET /runs/{id}`; the testing and production tables use `/v1/check` and `/v1/health`. API contract inconsistent.
- **CO-M7. Lines 11, 87 vs 212.** The diagram names Streamlit as the UI; the cut order refers to "the React UI (fall back to Streamlit)". React appears nowhere else. UI stack unclear.
- **CO-M8. Line 186.** Chunking and hybrid search are "ported from RAG_pipeline", never defined or linked. Hides how much of Sprint 3 is reuse vs new work.
- **CO-M9. Line 32 vs 266.** Tools self-register via `@tool` into `tools/registry.py` (module-level global state), yet line 266 marks "Factory instances (no global registry state)" as Done. Not reconciled.
- **CO-M10. Line 321.** "Comparatives are dropped, so direction claims use the original prior-year value" assumes a design choice never described. Say where comparatives are discarded and why.

### 🟢 Nit

- **CO-N1. Line 176.** Confidence features listed, but not how they combine or where the `ConfidenceGuard` threshold comes from. Point to where it will be decided (e.g. `docs/decisions.md`).
- **CO-N2. Lines 216, 225 vs 229–236.** "Tests at all three layers" next to a six-layer table. Name the three (unit, integration, smoke, per line 305).
- **CO-N3. Lines 157, 216.** `make test` / `make check` used as done criteria without saying what they run.
- **CO-N4. Line 298 vs 169–180.** Red-team test set "from Sprint 2" is not in the Sprint 2 task list. "Red-team" also means two things: a design review (308) and adversarial inputs (section 9).
- **CO-N5. Line 314.** "Report all three side by side": the three sets are never named together.
- **CO-N6. Line 315.** `LabelledClaim` appears only here; line 166 mentions `blind(claim)` but not this type.
- **CO-N7. Lines 33, 161.** `RateLimitedSource(CachedSource(...))` puts the rate limiter outside the cache, so cache hits wait. If intended, give a one-line reason; line 33 doesn't state the order.
- **CO-N8. Line 120.** "No IDF term saturation" conflates IDF weighting and TF saturation; `ts_rank_cd` lacks both.
- **CO-N9. Line 266.** "DI container" undefined; elsewhere the composition root is plain factories in `bootstrap.py`, and line 37 rejects heavier patterns.
- **CO-N10. Lines 255, 265–269, 315–322.** Status markers ("currently 100%", "Done", "S1 (done)") will go stale. Date them or move to `tasks/todo.md`.
- **CO-N11. Line 303.** "Every verdict has a citation, or it becomes Not Enough Info" literally requires NEI verdicts to cite too. Say "Every Supported/Refuted verdict".
- **CO-N12. Line 198.** "A2A" not expanded.

## Summary

Main gaps: missing context (problem statement and business questions, CO-M1, CO-M2) and internal contradictions (filter semantics CO-M3, 8-K schema CO-M4, news source CO-M5, API paths CO-M6, UI stack CO-M7).
