# Stage 7: Critic Review — PLAN.md (FeatureRange, lines 1–148)

Reviewers: egm-design (completed), egm-structural (completed), egm-style (completed). Standard: feature-spec-standard (design, structural). Context: `CLAUDE.md`, `docs/decisions.md`, `egm_context/pgvector_*.html` (style got only the two docs).

**Verdict: FAIL.** 3 Blockers (2 distinct), 28 Majors, 31 Nits before deduplication.

## Deduplicated headline issues

| # | Issue | Severity | Raised by |
|---|---|---|---|
| 1 | No "Alternatives considered" section; major choices (hexagonal, pgvector, RRF, BGE-M3, keyword leg, exact vs HNSW-first) not compared | 🔴 | DC-B1, SR-B1 |
| 2 | `(accession, chunk_hash)` unique key breaks re-chunking, blue/green re-embed, and duplicate in-filing text | 🔴 | SR-B2, DC-M5 |
| 3 | `cik` "never relaxed" vs HNSW path for no-company / cross-company queries; wrong-company = 0 overstated | 🟡 | SR-M1, DC-M3, ST-M7 |
| 4 | Filter set and ladder inconsistent: `fiscal_period` undefined as filter, `form` not marked never-relaxed, year widening direction unstated | 🟡 | SR-M2, SR-M3, DC-M7, ST-M5, ST-N8 |
| 5 | Stale factory sketch and decorator order (class-level `_builders`, no cache layer, old SEC decorator names) | 🟡 | SR-M4, SR-M5, DC-M11, ST-M1, ST-M2 |
| 6 | "domain imports no third-party SDKs" vs Pydantic | 🟡 | SR-M6, ST-M3 |
| 7 | No problem statement, goals/non-goals, or metric targets | 🟡 | SR-M8, DC-M1 |
| 8 | No risks section; unlisted risks: on-demand ingest, `relaxed_order` + RRF, partial 10-K/A | 🟡 | SR-M7, DC-M2 |
| 9 | Planner may silently pick HNSW for filtered queries; exact path not enforced | 🟡 | DC-M4 |
| 10 | Form filter vs amendments vs 8-K metadata | 🟡 | DC-M6 |
| 11 | Relaxation triggers on hit count, not relevance | 🟡 | DC-M8 |
| 12 | Relaxation level not passed to guards | 🟡 | DC-M9 |
| 13 | Disk cache may defeat freshness; per-process rate limit; no latency cap | 🟡 | DC-M10 |
| 14 | `ts_rank_cd` claim inaccurate; numeric tokenisation unchecked; `pg_search` needs an image change; no measurable swap trigger | 🟡 | DC-M12, ST-M6, SR-N7 |
| 15 | Built vs planned not distinguished (tense) | 🟡 | ST-M4 |
| 16 | Unsourced numbers (300k chunks, "fast", "no downtime") | 🟡 | ST-M8, SR-N8, DC-N1 |

Full per-reviewer findings follow.

---

## Design Critic (egm-design, feature-spec-standard) — completed. Verdict: FAIL. 1 Blocker, 12 Majors, 9 Nits.

### 🔴 Blocker

- **DC-B1. Lines 5–45, 37: Alternatives Rule.** Sections 1–3 propose single paths (hexagonal, pattern map, SOLID mapping) with no named alternative (plain layered / module-per-feature; hand-wired DI functions vs Factory classes; LangGraph vs plain function pipeline). L37's rejection reason is generic; L7 asserts hexagonal is "the standard way" without backing. Section 5 is better but omits one: BGE-M3 (already chosen) emits sparse lexical weights natively — a credible keyword leg with no extra index — not considered at L120. Add "Alternatives considered" to sections 1 and 5.

### 🟡 Major

- **DC-M1. Lines 1–3:** no problem statement, goals, non-goals. Section 5 metrics (L143–147) have no targets except wrong-company = 0: no latency budget, Recall@k floor or acceptable relaxation rate.
- **DC-M2. Whole range:** no Risks section; DC-M3–M12 are the unlisted risks. Add a "Risks & mitigations" table.
- **DC-M3. L99, 115, 118 vs 125, 145:** `cik` always/never dropped vs HNSW path with no company. Wrong-company = 0 only guarantees chunks match the *resolved* CIK; resolver errors (ticker collisions, successor CIKs like the XOM case in decisions) still yield wrong-company evidence. Decide unresolved → NEI or a separate cross-company mode; restate metric as resolver accuracy × filter correctness.
- **DC-M4. L124 vs 125: planner may choose HNSW for filtered queries.** With an HNSW index on the same column, `ORDER BY embedding <=> $q LIMIT k` with `WHERE cik=…` can use HNSW; at default `ef_search=40` and ~2% selectivity that returns under one row on average — silent, and it spuriously triggers the ladder and corrupts the relaxation metric. L141 gives no mechanism. Force exact path (`SET LOCAL enable_indexscan=off` or materialized CTE); add an EXPLAIN-asserting integration test.
- **DC-M5. L109 vs 110, 131: unique key breaks re-chunking and blue/green.** Chunker rebuild: identical chunks collide, new rows skipped, then deleted with the old `chunker_version` — data loss. Blue/green: can't be extra rows under this key; a different-dimension model needs a new column + index; unstated. Duplicate text inside one filing (boilerplate, repeated headers) is dropped, breaking `chunk_index`/`parent_id` continuity. Fix: add `chunker_version` and `chunk_index` to the key; separate `chunk_embeddings(chunk_id, embed_model, vector)` table.
- **DC-M6. L101, 103, 115, 130: form filter vs amendments vs 8-Ks.** `10-K/A` fails a hard `form=10-K` filter, contradicting "latest filed wins (amendments)". Part-III-only 10-K/As would suppress the original's risk factors and MD&A if the rule is per accession. EX-99.1 has no `dei:` fiscal tags. Fix: form families; latest-wins per (section, period); specify 8-K metadata source or declare out of scope.
- **DC-M7. L104, 115, 118: fiscal period filter undefined; ladder skips `form`.** Write the initial predicate and every ladder step as a table.
- **DC-M8. L117–118: relaxation on hit count, not relevance.** A wrong section route still returns k irrelevant hits and never relaxes → NEI at best, wrong Refuted at worst. Add a relevance trigger (similarity/reranker floor) or make section a boost, not a filter; measure section-misroute rate.
- **DC-M9. L118, 34: relaxation level not passed to guards.** Each step weakens the wrong-year defence (L93's core failure mode); widening years comes before dropping fiscal period, so the riskiest loosening is early. Level is only logged. Carry it on `RetrievedChunk`; have `PeriodMatchGuard`/`ConfidenceGuard` downgrade when level > 0; justify ladder order.
- **DC-M10. L132 with L33: cache may defeat freshness.** Submissions JSON is disk-cached (decisions 2026-10-31) with no TTL/bypass, so neither freshness path sees new accessions. Also: rate limiter is per-process (concurrent API workers can exceed 10 req/s together); no latency cap on in-check BGE-M3 embedding; NEI claims for future periods fire repeated fetches. Fix: submissions TTL or no-cache path; shared (Redis) rate limit; latency cap; negative cache.
- **DC-M11. L63–68: stale sketch** (class-level `_builders`, free global `tracer`, missing cache layer). Copying it reintroduces the removed defect.
- **DC-M12. L120: keyword-leg claims unchecked.** `ts_rank_cd` has no IDF and no k1 saturation; length normalisation is an optional flag; "close to BM25" unbacked. The `english` parser splits "391,035" and "$391.0B" and stems words, so exact numeric matching isn't established. `pg_search` is not in the `pgvector/pgvector:pg16` image (decisions 2026-11-04), so the swap means an image change. Add a tokenisation test for numbers and Item headings.

### 🟢 Nit

- **DC-N1. L124, 126:** 300k chunks underived; partitioning upgrade has no trigger (corpus size or p95 latency).
- **DC-N2. L125:** `relaxed_order` needs a materialized CTE for strict order (RRF is rank-based); use `SET LOCAL` so settings don't leak if pooling is added.
- **DC-N3. L115:** default year set (claim year + 1 prior) can't serve multi-year claims ("over three years", CAGR).
- **DC-N4. L74–88:** layout omits `domain/retrieval.py`, `domain/errors`, `tests/fakes.py`; `notes` section (L117) undefined in L106 examples and for 10-Q.
- **DC-N5. L21:** dependency rule covers only `domain`; nothing stops `tools/`, `retrieval/`, `agents/` from importing SDKs and bypassing `bootstrap.py`.
- **DC-N6. L29 vs 31:** `retrieval.mode=hybrid` vs `hybrid_rrf`. Pick one.
- **DC-N7. L43:** shared `Verifier` contract suite can only check shapes; `plain_llm` and `full` legitimately differ on citations. Say what the contract is.
- **DC-N8. L133:** "security row 8" outside range; make self-contained.
- **DC-N9. L131:** blue/green doubles vector storage and needs an HNSW rebuild; no footprint estimate (~300k × 1024 × 4 B ≈ 1.2 GB per model before index).

---

## Structural (egm-structural, feature-spec-standard) — completed. Verdict: FAIL. 2 Blockers, 8 Majors, 10 Nits.

Heading map: H1 (L1); H2 sections 1–5 (L5, L23, L39, L71, L91); H3 Sketch (L47); H3s in section 5 at L95, L113, L122, L128, L136, L143. No skipped levels.

### 🔴 Blocker

- **SR-B1. Whole range (L37 only rejection text): no Alternatives Considered.** L37 rejects four patterns with one generic line. Major choices get no comparison: hexagonal vs simpler layered; pgvector vs dedicated vector store; RRF vs weighted/learned fusion; BGE-M3 vs other embedders; B-tree + exact scan vs partial/partitioned HNSW from the start. Only inline alternatives: `ts_rank_cd` vs `pg_search` (L120), exact vs HNSW (L124–125). The standard's Alternatives Rule is a hard gate. The rationale lives in `docs/decisions.md`, which the plan doesn't link.
- **SR-B2. L109 vs L111, L131: idempotency key blocks blue/green re-embed.** Unique `(accession, chunk_hash)` + `ON CONFLICT DO NOTHING` silently drops new-model rows. If vectors live in a separate table/column, the plan never says so.

### 🟡 Major

- **SR-M1. L99, L115, L118 vs L125:** `cik` "never relaxed"/"always", yet L125 routes "no company resolved / cross-company" to HNSW with no `cik` filter. Say whether unresolved-company claims are searched or go to Not Enough Info.
- **SR-M2. L104, L115, L118:** `fiscal_period` not in the hard filter list but the ladder "drops the fiscal period". `relaxation_ladder()` (L138) can't be implemented unambiguously.
- **SR-M3. L101, L118:** `form` "Hard filter" but not "never relaxed"; ladder says only company is never dropped. `docs/decisions.md` (2026-10-29) and CLAUDE.md say `cik` and `form` are never relaxed. Drift.
- **SR-M4. L29, L63–68:** sketch shows rejected class-level `_builders` factory; also references undefined free variable `tracer`.
- **SR-M5. L33, L68:** decorator stack lacks cache layer vs decided `traced(cached(retrying(provider)))`; SEC decorators named `CachedSource`/`RateLimitedSource` vs decided `JsonFetcher` stack; order not stated.
- **SR-M6. L21 vs L52:** "domain imports nothing from third-party SDKs" broken by `type[BaseModel]` in the sketch. State the Pydantic exception.
- **SR-M7. Whole range: no Risks & Mitigations section.** Unstated risks: on-demand ingest during a check (SEC <10 req/s, embed latency, partial ingest on failure; the spend cap is LLM-only); `relaxed_order` returning out-of-order results into rank-based RRF (docs recommend materialized CTE); partial 10-K/A amendments under "latest `filed` wins" with undefined tie-break unit; "security row 8" (L133) unlinked.
- **SR-M8. L1–3, L91–93, L143–147: no Problem Statement or Goals & Non-Goals.** Only retrieval has a problem paragraph (L93). Measures (L145–147) have a target only for wrong-company rate; none for wrong-period rate, Recall@k, latency. Non-goals (cross-company search? PDFs?) not collected.

### 🟢 Nit

- **SR-N1. L75–76 vs L138:** layout omits `domain/retrieval.py` and `errors.py`.
- **SR-N2. L87:** `tests/{unit/contract,…}` ambiguous; contract suite location (L43) should be explicit.
- **SR-N3. L47:** "Sketch" under SOLID illustrates section 2 patterns; move.
- **SR-N4. L9, L73:** fenced blocks lack info string; L49 uses `python`.
- **SR-N5. L106 vs L117:** router targets `notes`, but `section` examples list only `risk_factors`, `mdna`.
- **SR-N6. L118:** "widen the years by one" — direction unstated.
- **SR-N7. L120:** "no IDF term saturation" conflates IDF and TF saturation.
- **SR-N8. L124:** "about 300k chunks" unsourced; label as estimate or derive.
- **SR-N9. L125:** raised `hnsw.max_scan_tuples` has no value (default 20,000); `hnsw.scan_mem_multiplier` not mentioned.
- **SR-N10. L3, L133:** unlinked cross-references.

Verified: pgvector claims at L124–126 match the saved pages.

---

## Style (egm-style) — completed. 0 Blockers, 8 Majors, 12 Nits.

No style standard supplied; audited against the persona's own checks. Two themes: stale description of built code, and present tense used for both built and planned parts.

### 🟡 Major

- **ST-M1. Lines 29, 62–68: Factory row and sketch describe a replaced design.** `LLMFactory`/`RetrieverFactory`/`VerifierFactory` and a class-level `_builders` with `@classmethod create`; decisions 2026-10-29 replaced these with `ProviderFactory` instances and a `Container`. Update or label as superseded.
- **ST-M2. Lines 33, 68: Decorator list and order don't match decisions.** Line 68 `TracedLLM(RetryingLLM(llm))` vs decided `traced(cached(retrying(provider)))`; line 33 omits the LLM cache and names `CachedSource`/`RateLimitedSource` instead of the `JsonFetcher` stack (retry → rate limit → disk cache → HTTP). Line 33 says the order is set in `bootstrap.py` but never states it.
- **ST-M3. Line 21: Dependency rule conflicts with domain models.** "`domain` imports nothing from third-party SDKs", but the domain uses Pydantic (line 52; decisions 2026-10-28). Narrow to "no vendor or network SDKs; Pydantic allowed".
- **ST-M4. Lines 42–43, 138, sections 2–5: Tense doesn't separate built from planned.** "One shared contract test suite runs…", "These are pure functions with unit tests", tools/baselines "added without editing existing ones" (registering in `bootstrap.py` is an edit). Mark each item built or planned (status column or "(Sprint N)").
- **ST-M5. Lines 104, 115, 118: fiscal-period filter used without being defined.** Hard filters list omits `fiscal_period`, but the ladder ends "then drop the fiscal period". "Widen the years by one" gives no direction.
- **ST-M6. Line 120: inaccurate BM25 comparison and unmeasurable trigger.** `ts_rank_cd` lacks IDF weighting and TF saturation/length normalisation; name both. "If Recall@k shows the keyword leg is weak" has no threshold; give a measurable trigger for the `pg_search` swap.
- **ST-M7. Line 145: wrong-company claim overstates the guarantee.** "Wrong-company should be 0, since `cik` is a hard filter" holds only if the resolver picks the right company. Reword: "0 given correct resolution; any non-zero value is a resolver error." "Wrong-period rate" undefined.
- **ST-M8. Lines 124, 131: performance and availability claims without numbers.** "Exact scan … is fast" has no latency figure; "about 300k chunks" has no source (scope is 41 companies, decisions 2026-11-01); "No downtime" is intent stated as fact.

### 🟢 Nit

- **ST-N1. Line 3:** "following the proposal" unnamed; "must leave something that runs" vague — point to "Done when" (line 157).
- **ST-N2. Line 7:** "the standard way to keep agent systems testable" is appeal to convention; drop. "Changing a provider means changing one adapter" omits the `bootstrap.py` wiring.
- **ST-N3. Lines 9–19:** diagram arrows mix "calls" and "depends on"; add a legend.
- **ST-N4. Lines 29–30:** "Factory for baselines" overlaps "Factory" (`VerifierFactory` in both). Merge or explain.
- **ST-N5. Lines 34, 44:** "plug in" informal; "not one big `DataService`" is a straw man.
- **ST-N6. Lines 73–88:** layout misses `domain/retrieval.py`, `domain/errors`, `tests/fakes.py`, `experiments/`; `tests/{unit/contract,…}` reads as a nested path.
- **ST-N7. Lines 93, 115:** "a lot of text", "often returns", "many claims" unquantified.
- **ST-N8. Lines 99, 101:** `cik` "never relaxed" but `form` only "Hard filter"; CLAUDE.md says both never relaxed.
- **ST-N9. Lines 106, 117–118:** "relaxable" stated three times; drop line 117 sentence.
- **ST-N10. Lines 124–125:** "pgvector's own advice" uncited; raised `hnsw.max_scan_tuples` has no value; "you get" switches to second person.
- **ST-N11. Line 130:** "never touched" contradicted by line 131's rebuild/delete; scope to "never touched by a new filing".
- **ST-N12. Lines 133, 140, throughout:** "Security row 8" → "section 9, row 8"; British/American spelling mixed (normaliser vs `xbrl_normalizer`); contractions and "our code"; line 140 "an Item heading to `Section` normaliser" hard to parse.
