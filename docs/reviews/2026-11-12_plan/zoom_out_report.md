# Stage 5: Initial Zoom Out Review — PLAN.md

Target: `PLAN.md` (full file). Context: `CLAUDE.md`, `docs/decisions.md`, `egm_context/pgvector_*.html`.
Reviewers: egm-zoom-out (completed), egm-inventive-catalyst (see second part).

---

## Part A: Zoom Out (egm-zoom-out) — verdict: needs revision. 0 Blockers, 8 Majors, 7 Nits.

Context sufficiency: passes. PLAN.md alone never says what the product does (line 3 only says "following the proposal"); CLAUDE.md covers it. See N1.

The reviewer judged the core shape sound for this scope: ports and adapters, the "deliberately not used" list (line 37), filter-first exact search, and Postgres full-text search as the keyword leg. Most findings are about the plan going stale against `docs/decisions.md` and the code, plus speculative infrastructure in section 5.

### 🟡 Major

**ZO-M1. Lines 109 vs 131: the ingest key rules out the re-embedding plan.**
Line 109 makes `(accession, chunk_hash)` unique with `ON CONFLICT DO NOTHING`. Line 131 says a model change writes "the new vectors next to the old ones", and a chunker change rebuilds rows. Under that key, a new-model row for the same chunk text conflicts with the old row and is silently dropped; a new chunker that produces identical text is also deduplicated. The Sprint 4 chunking ablation (line 197) hits the same problem. Fix: the key includes `chunker_version` and `embed_model`, or vectors live in their own table keyed on (chunk, model). Cheap now, expensive as a migration later.

**ZO-M2. Lines 125–126: the HNSW, iterative-scan and partitioning path is YAGNI, and the domain already forbids its only use case.**
Line 125 keeps HNSW for "no company resolved, or cross-company search". `RetrievalFilter` (`filingcheck/domain/retrieval.py:61-67`) raises when `ciks` is empty; its comment says cross-company search "must be asked for explicitly elsewhere". No sprint, business question or tool uses cross-company search, and an unresolved company already falls to Not Enough Info. `docs/decisions.md:11` says a company filter keeps about 2% of chunks, so exact search covers every real query. Fix: drop HNSW, `iterative_scan`/`max_scan_tuples` and `cik` partitioning; keep one line "if a broad-query use case appears". This also removes the "exact vs HNSW path" integration test (line 249).

**ZO-M3. Line 132: the freshness design is unscheduled infrastructure, and on-demand ingest clashes with two other rules.**
(a) The daily job needs a scheduler; none is in the stack and no sprint owns it. (b) On-demand ingest writes to the shared index mid-check, but security row 4 (line 290) says tools are read-only. (c) Test sets are frozen with `as_of` (lines 164, 317), but the index would grow during an eval run, so results depend on run time unless retrieval also filters `filed <= as_of`, which the plan never says. Fix: a manual/CLI `ingest` before each eval run covers freshness for a capstone. If on-demand ingest stays, make it a separate write-capable step and add an `as_of` retrieval filter.

**ZO-M4. Lines 184 vs 97–115: 8-K Exhibit 99.1 chunks can't fill the hard-filter fields.**
`fiscal_year`/`fiscal_period` come from XBRL `dei:` tags (line 104), which press-release exhibits lack. The default `form` hard filter is `("10-K", "10-Q")` (`filter_for_claim`, `domain/retrieval.py:86`), so 8-K chunks are excluded by default. `source_kind` (line 184) is missing from the metadata table and from `ChunkMetadata`, and overlaps with `form`. The source line 212 says "always ships" has no defined way to be filtered or reached. Fix: say how a release gets its fiscal period (e.g. from the matching 10-Q) and pick one of `form` / `source_kind` as the filter column.

**ZO-M5. Lines 29–30 and 49–69: the factory design and code sketch are stale and contradict line 266.**
The sketch shows class-level `_builders` with `@classmethod create` and names `LLMFactory`/`RetrieverFactory`/`VerifierFactory`. `docs/decisions.md:15` replaced class-level registries with `ProviderFactory` instances plus a `Container` because global state leaked between tests; `filingcheck/bootstrap.py` matches. PLAN line 266 itself marks "Factory instances (no global registry state), DI container" as Done. Line 68 wraps `TracedLLM(RetryingLLM(llm))`, but the real stack is `traced(cached(retrying(provider)))` (`docs/decisions.md:45`). Fix: replace the code sketch with a one-line description of the composition root. Otherwise a contributor copies it and brings back the fixed bug.

**ZO-M6. Line 32: the tool registry brings back global state and duplicates LangGraph's tool binding.**
A module-level registry filled by `@tool` decorators is the global mutable pattern `docs/decisions.md:15` removed. LangGraph/LangChain already derive tool specs from typed functions or Pydantic schemas, which also covers the argument validation security row 3 (line 289) asks for. Fix: an explicit tool list in the `Container`, bound with the framework's tool mechanism.

**ZO-M7. Lines 35 and 271: Repository and migration plans conflict with decisions already made.**
`adapters/storage/repositories.py` with four repositories doesn't exist; the real file is `adapters/storage/postgres.py` with `PostgresFactRepository`. `RunRepository` has no owner: eval results are JSON files in git (`docs/decisions.md:42,57`). Line 271 lists Alembic for S1, but `docs/decisions.md:24` and `postgres.py:18` say no Alembic until a second table exists (S3 at earliest, `docs/decisions.md:26`). Fix: move Alembic to S3 with its trigger; drop `RunRepository` unless the audit trail needs it.

**ZO-M8. Line 197: "single agent vs multi-agent" is a second system, not an ablation.**
The architecture is one LangGraph graph (line 188); no multi-agent variant is designed. Sprint 4 already carries API, UI, deployment and the full eval. It serves no business question. Fix: drop it, or put it first in the cut order (line 212).

### 🟢 Nit

- **ZO-N1. Line 3:** no one-paragraph objective or link to CLAUDE.md; a reader of PLAN.md alone can't tell what is checked or why.
- **ZO-N2. Lines 11, 27, 64:** Ollama named as an adapter and factory builder, but nothing uses it. Breaks line 37's own rule. Mark as example or remove.
- **ZO-N3. Lines 28, 33, 161, 49–56:** names drifted from code. `xbrl_normalizer.py` → `adapters/sec/xbrl.py`; `CachedSource`/`RateLimitedSource` → `JsonFetcher` + `RetryingFetcher`/`RateLimitedFetcher`/`CachedFetcher`; line 33 omits the outer retry layer (`docs/decisions.md:18`); the `LLMPort.complete` sketch lacks the `thinking` parameter. Describe ports in words.
- **ZO-N4. Diagram (lines 9–19) and section 8:** the Redis LLM cache (`docs/decisions.md:48-49`, `adapters/cache/redis.py`) exists but is absent from the plan.
- **ZO-N5. Lines 198, 212 vs CLAUDE.md:** PLAN says A2A is dropped; CLAUDE.md still puts it first in the cut order and as a stretch goal. CLAUDE.md lists a "news fetcher" tool PLAN doesn't have (and that would break security row 4), while PLAN line 283 names "retrieved news articles" as an injection source though line 133 says only EDGAR is indexed. Pick one story.
- **ZO-N6. Line 216 vs 247:** "every feature ships with tests at all three layers" contradicts the calculator row marking integration/smoke "n/a". Say "where applicable".
- **ZO-N7. Line 255:** "currently 100%" is status, will go stale. Keep it in sprint reports.

### Reuse notes

- `domain/retrieval.py` already has `Section`, `ChunkMetadata`, `RetrievalFilter`, `filter_for_claim`, `relaxation_ladder`. Section 5's "Code" list (line 138) should point to it. `ChunkMetadata` still lacks `chunk_hash`, `chunker_version`, `embed_model`, `source_kind` — the place to settle ZO-M1 and ZO-M4.
- The `Retriever` port docstring (`domain/ports.py:75-79`) already states the "same filters on both legs" rule; line 119 can reference it.
- The plan's pgvector claims match the saved pages (10% filter with `ef_search = 40` ≈ 4 rows, iterative scans in 0.8+, `max_scan_tuples`, exact search for selective filters).

---

## Part B: Inventive Catalyst (egm-inventive-catalyst) — REVIEW mode, advisory only. 6 Majors, 4 Nits.

Verdict: false compromises found. Architecture mostly balanced; problems sit in retrieval and freshness. Findings IC-M1 and IC-M2 are closest to Blockers.

### 🟡 Major

**IC-M1. Lines 101, 104–105, 115, 184, 212, 318: the hard `form` filter conflicts with the must-ship 8-K source.**
`form` is a hard, never-relaxed filter. The 8-K Exhibit 99.1 source exists to answer claims before the 10-Q/10-K exists (line 318), but a quarterly claim filtered on `form=10-Q` drops every 8-K chunk — exactly the timing-gap case. 8-K metadata also fails the year filter: `fiscal_year` comes from XBRL `dei:` tags (absent on 8-K exhibits) and `period_end` from submissions `reportDate`, which for an 8-K is the event date. 
Resolution (Segmentation): filter on a source set derived from the claim's period (`source_kind ∈ {8k_release, 10q}` for a quarter) rather than raw `form`; derive 8-K fiscal period from the release text or the later XBRL filing; keep `cik` as the only never-relaxed filter. Cost: a period→source-set mapping to test; 8-K period inference can be wrong (cite `period_end` explicitly).

**IC-M2. Lines 184–186, 212: the cut order cuts the stack the must-ship 8-K source depends on.**
Qualitative claims can be cut, but 8-K text is only served through the S3 retrieval stack (chunking, BGE-M3, hybrid RRF). Cutting qualitative work either drops the 8-K source or keeps the whole stack.
Resolution (Extraction): parse Exhibit 99.1 tables into `Fact`-like records via the planned `table_parser` and answer numeric 8-K claims through the exact-lookup path, citing the table span. Vector retrieval then serves only qualitative claims and can be cut alone. Cost: table parsing is fragile across release formats; non-GAAP labels need their own normaliser.

**IC-M3. Line 118: the relaxation ladder triggers on hit count, which filter-first exact search rarely produces.**
Exact kNN always returns top-k if ≥ k rows match, however irrelevant. A company-section-year slice holds dozens to thousands of chunks, so on the dense leg the ladder almost never fires; "right filters, wrong passage" goes undetected. The keyword leg returns only tsquery matches, so the legs relax differently, breaking line 119's "same filters on both legs".
Resolution (Dynamics): trigger relaxation on relevance (reranker or similarity floor on fused top-k), applied once to the shared filter so both legs step down together. Cost: threshold needs calibration (same held-out set as the abstain threshold) and recalibration per `embed_model`.

**IC-M4. Lines 99, 115, 124–125, 141, 249: the HNSW "broad query" path contradicts "cik always" and puts the default path at risk.**
`cik` is "always" and "never relaxed", yet line 125 plans HNSW for "no company resolved / cross-company". Two further problems: (a) once an HNSW index exists, the Postgres planner may pick it for company-filtered `ORDER BY embedding <-> q LIMIT k` queries, giving the post-filter shortfall the plan avoids (pgvector docs: ~4 rows from `ef_search=40` at 10% selectivity); line 141 doesn't say how exact search is enforced. (b) `relaxed_order` feeds rank-only RRF, and the plan omits the materialized-CTE re-sort the docs give.
Resolution (Segmentation): split cross-company claims into per-company sub-claims (claim splitting already in S2, line 171); unresolvable company → Not Enough Info. Index, planner risk and a test row (line 249) disappear. If kept: materialized-CTE re-sort and `SET LOCAL` planner pinning. Cost: one query per company; planner pinning is brittle across Postgres versions.

**IC-M5. Lines 132, 274: on-demand ingest runs inside the synchronous check.**
Latency: fetch, parse, chunk and BGE-M3 embed of a whole filing inside the claim, under the SEC <10 req/s limit, in S3 — background jobs only arrive in S4. Duplicate work: several claims about one company each trigger the same ingest. Repeated SEC calls: "not yet filed" isn't negatively cached. Scope growth: untrusted draft content decides which companies get ingested. Cap mismatch: the per-claim budget is LLM-shaped and doesn't bound embedding time.
Resolution (Intermediary + Beforehand Cushioning): deduplicated ingest job per (cik, accession) that claims wait on with a timeout, falling back to Not Enough Info "pending ingest"; negative-cache "not yet filed" with a TTL; restrict on-demand ingest to in-scope companies; poll submissions more often around earnings dates. Cost: a queue to run, a "pending" state for reviewers, stale results inside the TTL.

**IC-M6. Lines 103, 130: "latest filed wins" treats amendments as whole-filing replacements.**
Most 10-K/As are partial (e.g. Part III only). Applied at filing level, an amendment hides the original MD&A and risk factors. A raw `form` of `10-K/A` also fails a hard `form=10-K` filter, so the amendment may never be retrieved.
Resolution (Segmentation): tie-break per (cik, fiscal period, section) — latest filing that contains that section wins; normalise `10-K/A` → `10-K` + `is_amendment`. Cost: ingest records which sections each accession contains; more filter logic to test.

### 🟢 Nit

- **IC-N1. Lines 33, 161: SEC decorator order rate-limits cache hits.** `RateLimitedSource(CachedSource(...))` (decisions: retry → rate limit → disk cache → HTTP) makes cached reads wait for tokens. Fair access only needs network calls limited; the LLM stack already puts cache outside retry. Proposed: cache → retry → rate limit → HTTP; re-check the stack's integration test.
- **IC-N2. Lines 111, 131: blue/green re-embedding assumes vectors share a column.** A pgvector column has a fixed dimension, so a new-dimension model can't sit "next to" the old one. The exact-search B-tree on `(cik, form, fiscal_year)` lacks `embed_model`, so filtered scans read both sets mid-migration. Proposed: one vector column/table per model, or at ~300k chunks a rebuild into a new table plus swap.
- **IC-N3. Line 120: `ts_rank_cd` comparison inaccurate.** "No IDF term saturation" conflates two things: `ts_rank_cd` has no IDF and no BM25-style TF saturation; length normalisation is off by default. The upgrade trigger should name the real gap (IDF).
- **IC-N4. Doc drift.** Lines 29, 63–68: stale class-level factory sketch and `TracedLLM(RetryingLLM(llm))` vs decisions' `ProviderFactory` + `Container` and `traced(cached(retrying(provider)))`. Lines 33, 154: Redis LLM cache and its fail-open behaviour absent; compose line lists only Postgres and Langfuse. Line 271: Alembic marked S1, decisions defer it to the second table (S3).

---

## Overlap between Part A and Part B

| Topic | Zoom Out | Inventive Catalyst |
|---|---|---|
| 8-K source vs hard filters | ZO-M4 | IC-M1, IC-M2 |
| HNSW / cross-company path | ZO-M2 | IC-M4 |
| On-demand ingest / freshness | ZO-M3 | IC-M5 |
| Re-embedding key / column | ZO-M1 | IC-N2 |
| Stale factory sketch, Redis, Alembic | ZO-M5, ZO-M7, ZO-N4 | IC-N4 |
