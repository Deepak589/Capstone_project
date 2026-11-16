# Stage 8: Intermediate Zoom Out — PLAN.md (full file)

Reviewer: egm-zoom-out (completed), with zoom-out-standard. Read PLAN.md, the Stage 5–7 reports, CLAUDE.md, docs/decisions.md; spot-checked `filingcheck/domain/retrieval.py` and `filingcheck/tools/`. PLAN.md was not edited between stages.

**Verdict: needs revision, mostly by cutting.** 0 Blockers, 7 Majors, 4 Nits.

## Overall judgement

About 60 findings across Stages 5–7 trace back to five speculative features in section 5 and Sprint 3:
- the HNSW / cross-company search path
- on-demand and daily ingest
- blue/green re-embedding
- the relaxation ladder
- "latest filed wins" for amendments

Earlier stages mostly propose more machinery to fix them (job queues, negative caches, Redis rate limiter, planner pinning, materialized-CTE re-sort, form families, per-section amendment tie-breaks, relevance-triggered relaxation, separate embeddings table). For a 10-week capstone whose must-ship core is numeric checking with citations, most of that is over-building. Deleting the five features resolves the same findings with less code, fewer tests and fewer risk rows.

## 🟡 Major

**Z8-M1. Lines 125–126, 141, 249: delete the HNSW path rather than harden it.**
Resolves ZO-M2, IC-M4, DC-M3 (part), DC-M4, DC-N2, SR-M1, SR-N9 and the planner-pinning / materialized-CTE proposals. `RetrievalFilter` already refuses empty `ciks`; no sprint or business question needs cross-company search; with no HNSW index the planner can't choose one. Fix: one line — "Unresolved company → Not Enough Info; cross-company search out of scope; add HNSW only if a broad-query use case appears."

**Z8-M2. Line 132: drop on-demand ingest and the daily job; manual `filingcheck ingest` before evals and demos.**
Resolves ZO-M3, IC-M5, SR-M7 (ingest risks), the scheduler gap, the security row 4 conflict and the `as_of` conflict. Scope creep: dedup ingest job, "pending ingest" state, negative cache with TTL, earnings-date polling, Redis shared rate limit (one API worker makes the per-process limiter enough). Keep (cheap, real): `ingest` must bypass or expire the cached submissions JSON (DC-M10); retrieval needs a `filed <= as_of` filter so eval runs stay reproducible as the index grows. Record "latest-quarter claims need a fresh ingest" as a known limitation in section 11.

**Z8-M3. Lines 109–111, 131: replace blue/green with "rebuild on change"; no separate embeddings table.**
Resolves ZO-M1, SR-B2, DC-M5, IC-N2, DC-N9, ST-N11. At ~41 companies, re-embedding everything is a batch job of hours; "no downtime" isn't a requirement for a single-user capstone. Fix: key chunks on `(accession, chunker_version, chunk_index)` (keeps the chunking ablation and duplicate in-filing text working); `chunk_hash` a plain column; `embed_model` a column, drop and re-embed when the model changes. Downgrade the Stage 7 Blocker to Major: it is a key-definition fix.

**Z8-M4. Lines 106, 117, 118: cut the relaxation ladder; make `section` a rerank boost.**
Resolves IC-M3, DC-M7, DC-M8, DC-M9, CO-M3, SR-M2, SR-M3, ST-M5, SR-N6, DC-N3 (part). The later ladder steps weaken the wrong-year defence line 93 calls the main failure mode, contradicting "abstain over guessing", and with filter-first exact search it rarely fires (IC-M3). Relevance-triggered relaxation is scope creep: a second calibrated threshold next to the conformal abstain threshold (decisions 2026-11-02), re-tuned per `embed_model`. Fix: hard filters `cik`, form set, year set, `filed <= as_of`; section becomes a rerank boost; zero hits → Not Enough Info. Relaxation logging, guard plumbing and the "distribution of relaxation levels" metric (line 147) go. `relaxation_ladder()` in `domain/retrieval.py` can be left unwired or deleted.

**Z8-M5. Lines 101, 103, 130, 184: give the must-ship 8-K source a minimal design; skip form families and per-section amendments.**
Strongest earlier finding set (IC-M1, IC-M2, ZO-M4, CO-M4, DC-M6). Smallest fix: add `8-K` to the `forms` tuple in `filter_for_claim` (one line); drop `source_kind` (duplicates `form`); assign an 8-K's fiscal period deterministically — the latest period end before its filing date, from the company's existing XBRL period calendar. Amendments: skip `10-K/A` and `10-Q/A` at ingest (partial amendments are rare among 41 large filers); add a non-goal line. XBRL facts already handle restatements via latest-filed-wins in `FactRepository`.

**Z8-M6. Lines 182–190, 192–199, 212: Sprint 3 and Sprint 4 are overloaded and the cut order skips the cuts that matter. Missed by all earlier stages.**
Sprint 3 (2 weeks): 8-K source, filing-text ingestion, three chunkers, hybrid + RRF, query rewriting, three tools, LangGraph graph, PlainRAG baseline, failure taxonomy. Sprint 4 (2 weeks): API with background jobs, auth, per-key rate limits, retention and redaction (lines 274–277), UI, cloud deployment, full eval + four ablations, MCP — then the timed reviewer test over the holidays. The cut order (line 212) names only MCP, cloud, qualitative claims and the UI; but the 8-K source and PlainRAG (business question 3) both depend on the retrieval stack (IC-M2), and IC-M2's own table-parser answer is bigger than the problem. One cut order:
1. Ship one chunker (section-aware, tables marked). Drop the chunking ablation and the three-strategy row (line 31).
2. Drop "single vs multi-agent" (ZO-M8).
3. Move S4 production hardening (background jobs, API keys, per-key rate limit, retention, redaction) into the cut order ahead of the UI. None serves business questions 1–5.
4. Add a fallback rung "hybrid → keyword-only (Postgres FTS)": serves 8-K numeric spans and PlainRAG without BGE-M3 or vectors.
Keep DC-M12's tokenisation test ("391,035" must match under the `english` parser), which matters more on the keyword-only path.

**Z8-M7. Whole document: Stage 7 process standards over-applied; satisfy with links and short lists, not new sections.**
- Alternatives (DC-B1, SR-B1): link `docs/decisions.md` from line 3; add at most five one-line "rejected because" entries (HNSW-first, semantic cache, dedicated vector DB, A2A, multi-agent). Major, not Blocker.
- Risks (DC-M2, SR-M7): most disappear after Z8-M1–M5. Add the 2–3 survivors (8-K period mapping, manual-ingest staleness, resolver errors behind "wrong-company = 0") to section 11, not a parallel section.
- Problem statement (CO-M1, CO-M2, SR-M8): one paragraph plus the five business questions (false-supported target < 5%), copied or linked from CLAUDE.md.

## 🟢 Nit

- **Z8-N1. Lines 91–147, altitude:** section 5 fixes S3 storage details that decisions 2026-11-01 says will be designed in Sprint 3. After the cuts, shrink to principles: hard-filter set, filter-first exact search, same filters on both legs, append-only.
- **Z8-N2. Lines 29–30, 49–69:** delete the code sketch rather than update it; one sentence on `ProviderFactory` + `Container` in `bootstrap.py`. Resolves ZO-M5, DC-M11, SR-M4–M6, ST-M1–M3.
- **Z8-N3. Line 32:** registry unbuilt (`tools/` holds only `__init__.py`). Use LangGraph tool binding with an explicit list in the `Container` (ZO-M6, CO-M9).
- **Z8-N4. Lines 11, 27, 64, 271:** drop Ollama (ZO-N2); move Alembic to "when the chunks table lands (S3)" (ZO-M7).

## Small fixes from earlier stages to adopt as-is

- Reword wrong-company = 0 as "given correct resolution" (ST-M7).
- Fix the `ts_rank_cd` description: no IDF, no TF saturation (IC-N3).
- Reconcile API paths (`/v1`) and the UI stack (CO-M6, CO-M7).
- Remove the "news articles" injection source or say where news comes from (CO-M5, ZO-N5).
- Add Redis to the stack and compose lines (ZO-N4).
- SEC decorator order cache → retry → rate limit → HTTP (IC-N1) is a code change; record in `docs/decisions.md`, not PLAN.

## Scope creep: reject

Separate `chunk_embeddings` table; blue/green; ingest jobs and queues; "pending ingest" state; negative cache with TTL; earnings-date polling; Redis shared rate limit; planner pinning, EXPLAIN tests and materialized CTE; form families; per-section amendment tie-break; relevance-triggered relaxation; passing relaxation level to guards; Exhibit 99.1 table-to-Fact parser with non-GAAP normaliser; partitioning trigger; a full alternatives section; a separate risks section.
