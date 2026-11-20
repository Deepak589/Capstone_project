# RAG architecture

How FilingCheck finds filing passages for qualitative claims. Numeric claims go to XBRL first (see `docs/decisions.md`); this path serves what XBRL cannot answer. The agent that calls these tools is in `docs/agent.md`.

## Current design

```
10-K / 10-Q / 8-K HTML -> sections (by Item title) -> section-aware chunker (tables marked)
  -> BGE-M3 embedding (context line on the embedding input only)
  -> Postgres `chunks` (pgvector + tsvector/GIN) + `filings` (one row per filing: parse_hash, n_chunks)
claim (+ HyDE passage) -> hard filters (cik, form set, fiscal year set, fiscal period, filed <= as_of)
  -> dense leg + keyword leg (same filters) -> RRF -> section boost -> optional reranker (off by default)
```

- **Filters:** hard filters are never relaxed; too few hits means Not Enough Info. Section and exact year are soft boosts.
- **Search:** filter first, then exact search. No HNSW.
- **Ingest bookkeeping (20 Nov):** `filings` row per (accession, chunker_version), written in the same transaction as the chunks. A re-run re-parses stored filings from the local cache (no download, no embedding): same `parse_hash` and chunk count -> skip; different -> `stale` (warning, exit 0); `ingest-text --refresh` replaces a stale filing's chunks in one transaction. `ingest-text --audit` lists missing and stale filings per ticker without downloading or embedding. The index is append-only except `--refresh`.
- **HyDE:** on by default (`HYDE=false` turns it off). Applied for the agent's `filing_search` tool and `eval-retrieval`; not for the `plain_rag` baseline, which stays a plain chatbot search.
- **Reranker:** `bge-reranker-v2-m3` as a Retriever decorator, **off by default**; `RERANK_MODEL=BAAI/bge-reranker-v2-m3` turns it on.
- **Code:** `adapters/sec/filing_text.py`, `adapters/sec/filings.py`, `retrieval/chunking/section_chunker.py`, `adapters/embedding/`, `adapters/storage/chunk_store.py`, `retrieval/search/rerank.py`, `application/ingest_text.py`, `eval/retrieval.py`.

## Status (17 Nov 2026)

- Index: 11 of 41 companies, 146 filings, 34,697 chunks. Full run not finished.
- HyDE built 17 Nov (`retrieval/search/hyde.py`, `eval-retrieval --hyde`); results below. Query rewrite and 8-K Exhibit 99.1 ingest not built.
- Retrieval eval on the 46-claim pilot gold set (rows not yet hand-checked, so provisional), k=8, `as_of` 2026-11-03:

| Mode | Reranker | Recall@1 | Recall@3 | Recall@8 | MRR |
|---|---|---|---|---|---|
| Product (company + period filters) | on | 39% | 57% | 78% | 0.50 |
| Product | off | 43% | 70% | 80% | 0.56 |
| Plain (no company filter) | on | 22% | 26% | 46% | 0.27 |
| Plain | off | 28% | 46% | 57% | 0.37 |

  HyDE (17 Nov, Haiku 5.5, reranker off, same 46 claims, k=8):

| Mode | Search | Recall@1 | Recall@3 | Recall@8 | MRR | Missed |
|---|---|---|---|---|---|---|
| Product | hybrid | 43% | 70% | 80% | 0.56 | 9 |
| Product | hybrid + HyDE | 48% | 76% | 87% | 0.62 | 6 |
| Plain | hybrid | 28% | 46% | 57% | 0.37 | 20 |
| Plain | hybrid + HyDE | 28% | 46% | 65% | 0.39 | 16 |

  HyDE found evidence for 3 product claims and 5 plain claims that hybrid missed, and lost 0 product and 1 plain. Cost: one Haiku call per search, and mean search time rose from 0.2 s to 1.8 s (product). File: `2026-11-17_retrieval_hyde_norerank.json`. The HyDE passage and the gold claim were both written by an LLM, so some of the gain may come from matching LLM wording; the real-article set will show whether it holds.

  **Read these numbers with care:** Recall@8 of 80% is a ceiling, not the real figure. It uses the gold company and period, and the claims were written by an LLM from the passage itself, so claim and evidence share wording (the same kind of circularity as the template set). Report the real-article set for the honest number. The `plain_rag` baseline runs without the reranker, so its row is "Plain, off".

  Files: `filingcheck/eval/results/2026-11-17_retrieval.json`, `2026-11-17_retrieval_norerank.json`. Filters add about 23 points of Recall@8. The reranker did not help on this set; cause not yet checked. With 46 claims the product-mode gap is one claim.

## Decision log (moved from decisions.md)

Later entries replace earlier ones where they say so.

- 2026-10-29: Metadata filtering: `cik` and `form` are hard filters never relaxed; fiscal year is a hard set (claim year + prior year) plus a soft boost for the exact year. A relaxation ladder loosens section, then years, then fiscal period when hits are too few, and logs the level used.
- 2026-10-29: Filter first, then exact vector search (B-tree on `cik, form, fiscal_year`) as the default. At ~50 companies a company filter keeps ~2% of chunks, so exact search is fast and has perfect recall; HNSW post-filtering would return too few rows. HNSW + `hnsw.iterative_scan` only for broad queries.
- 2026-10-29: Dense and sparse search get identical filters before RRF fusion, so fusion never mixes in unfiltered results.
- 2026-11-01: `filings` and `chunks` tables are designed in sprint 3 (7 Dec), not now. They need typed columns (cik, form, fiscal_year, fiscal_period, period_end) for the hard B-tree filters; everything stays in the `public` Postgres schema (3 tables, namespaces only add `search_path` confusion). No foreign key from `facts.accession` to `filings`, because facts are ingested before filing lists.
- 2026-11-04: Sparse retrieval leg is BM25-style keyword search, v1 on Postgres full-text search (`tsvector` + GIN, `ts_rank_cd`). Keeps one database and no new dependency; exact filing terms that embeddings blur still match. `ts_rank_cd` is not true BM25, so `pg_search` (real BM25) is the upgrade if Recall@k shows the keyword leg is weak.
- 2026-11-08: The chunk index is append-only, keyed on accession. Filings never change after they're published, so new filings add chunks and nothing is re-embedded. Unique `(accession, chunk_hash)` makes ingest idempotent. `chunker_version` and `embed_model` on every chunk limit re-embedding to our own changes; a model change is blue/green (new vectors beside the old ones, then switch), so there's no downtime.
- 2026-11-08: Index freshness: a daily job ingests new accessions, plus on-demand ingest when a claim's period isn't indexed yet. Without on-demand, claims about the latest quarter come back Not Enough Info exactly when a reviewer needs them checked. On-demand ingest counts against the per-claim step and spend cap.
- 2026-11-09: No relaxation ladder. Hard filters (`cik`, form set, fiscal year set, fiscal period for quarter claims, `filed <= as_of`) are never loosened; too few hits means Not Enough Info. Loosening years or periods invites the wrong-year match that filtering exists to stop, and with filter-first exact search the ladder rarely fired anyway. `relaxation_ladder()` and `relaxation_level` deleted. Replaces the ladder part of the 2026-10-29 entry.
- 2026-11-09: Section is a rerank boost (`RetrievalFilter.prefer_sections`), not a filter. Without a ladder a misrouted section would hide the right passage; a boost still ranks the routed section first.
- 2026-11-09: No HNSW index. Every query has a resolved company, so exact search over the filtered rows covers it; cross-company search is out of scope and an unresolved company goes to Not Enough Info. An HNSW index on the same column could be picked by the planner for filtered queries and return too few rows. Add it only if a broad-query use case appears.
- 2026-11-09: Chunk key is `(accession, chunker_version, chunk_index)`. The 2026-11-08 key `(accession, chunk_hash)` silently dropped new-chunker rows with identical text and repeated boilerplate within a filing. Blue/green re-embedding dropped: a model change re-embeds everything as a batch job; at this scale that takes hours and no-downtime isn't a requirement. Replaces the key and blue/green parts of the 2026-11-08 entry.
- 2026-11-09: Freshness is a manual `filingcheck ingest` before each eval run and demo; it must bypass the cached submissions JSON. The daily job and on-demand ingest during a check are dropped: on-demand ingest made a read-only check write to the index, added fetch-and-embed latency per claim, and made eval results depend on when they ran. Known limitation: a quarter filed since the last ingest gets Not Enough Info. Replaces the 2026-11-08 freshness entry.
- 2026-11-09: 8-K Exhibit 99.1 chunks use `form = 8-K` (no separate `source_kind`, which duplicated `form`) and get their fiscal period from the latest period end before the filing date, read from the company's XBRL period calendar, because press releases carry no `dei:` fiscal tags. `10-K/A` and `10-Q/A` are not ingested as text: most are partial (e.g. Part III only) and would need per-section tie-breaks; XBRL already handles restated numbers.
- 2026-11-09: One chunker (section-aware, tables marked) instead of three strategies; the chunking ablation and the single- vs multi-agent ablation are dropped from Sprint 4. Neither serves a business question and both compete with must-ship work.
- 2026-11-10: Retrieval keeps hybrid search + RRF and adds HyDE and a cross-encoder reranker (`bge-reranker-v2-m3`). RRF is the merge point for every leg (dense, keyword, rewrites, HyDE). No component is dropped up front: each is ablated in S3/S4 and removed if it adds no recall or false-supported gain. Prior evidence from RAG_dev: AND-ed `plainto_tsquery` matched 0/141 positives; OR-ed query recovered 3/34 dense misses; true BM25 11/34 with no end-to-end gain. HyDE passages are search queries only, never evidence.
- **Sections by Item title, not number.** 10-Q Part I Item 1 is the financial statements, Part II Item 1 is legal proceedings. The longest span per section wins, which skips the table of contents. Text outside any Item (bank 10-Ks that wrap the annual report in a cross-reference index, e.g. JPM) is kept as `other`: section only boosts ranking, so dropping text would only lose evidence. A filing with no Item or PART heading line at all (Intel, GE, McDonald's 10-K: Items only in a cross-reference index table) is one `other` section; before 20 Nov it gave 0 chunks and ingest reported success. A filing with 0 chunks is now an ingest failure (`failed`, CLI exit 1). Coverage on real filings: AAPL 10-K 96%, 10-Q 95%, JPM 10-K 99% (rest is cover page and ToC).
- **Chunk fiscal period from companyfacts `fy`/`fp` per accession**, the filing's own DocumentFiscalYearFocus/PeriodFocus. Same source as the facts table, so text and XBRL agree on "Q2 fiscal 2024". A filing with no XBRL entry is skipped rather than given a guessed period.
- **Chunk text is verbatim**; the context line (ticker, form, fiscal period, section title) is added only to the embedding input. Cited spans are checked against chunk text, so the stored text must be filing text.
- **Keyword leg uses `websearch_to_tsquery` with words OR-ed.** It never raises on odd input, applies the same `english` parser as the index (numbers like "391,035" and "Item 1A" match, tested), and quotes/leading "-" are stripped so claim text can't steer the query.
- **Reranker is a Retriever decorator** (`RERANK_MODEL`, empty = off), so the ablation needs no code change. Boosts are re-applied on reranker scores. Motivating case: dense search ranked Americas MD&A paragraphs above the Greater China one for "net sales decreased in Greater China".
- **`plain_rag` baseline searches all companies** (`RetrievalFilter(any_company=True)`, as_of only) with the claim text, no reranker, one LLM call over the top 8. That is what a RAG chatbot does, so the comparison shows what company/period filtering and tools add (business question 3). The product filter still requires a company; `any_company` must be asked for explicitly.
- **Golden set for the text path (16 Nov).** Claims are written by Sonnet 5.5 from seeded random prose passages (risk factors, MD&A, business; no tables; >= 400 chars; filed <= as_of): one claim the passage states, one it directly contradicts, plus the verbatim quote that decides both. Code checks the quote is in the passage (stored as the passage's own text), both claims name the company and the passage's fiscal period, and they differ. Whether the quote really supports or contradicts each claim is a human call: every row goes to the hand-check CSV, and the set counts as golden only after sign-off. No Not Enough Info claims yet (generating "silent" claims reliably needs its own check). The first rule also rejected claims mentioning any other year ("founded in 1975", "its 2023 Form 10-K"); dropped, since only the claim's own period matters.
- **Retrieval eval matches evidence by quote, not chunk id**: a hit is a chunk from the evidence's filing that contains the quote. Survives re-chunking and duplicate boilerplate across filings. "product" mode uses the gold company and period (upper bound; claim extraction won't always recover them); "plain" mode searches all companies like the baseline.
- **One-row-table headings (Amazon, Cisco).** These filers lay out "Item 1A. | Risk Factors" as a one-row table, so every chunk landed in `other`. A single-row table now counts as a heading line; a multi-row table (ToC) never does. The chunker version stays `section-v1`: for every other filing the output is identical, so only filings with no titled chunk are deleted and re-indexed.
- **2026-11-17: HyDE is a Retriever decorator that fuses two searches with RRF.** One short LLM call (Haiku, thinking off, 200 tokens) writes a filing-style passage for the claim. The inner retriever searches with the claim and with the passage, same filters on both, and RRF merges the two lists. The passage is a search query only; it is never returned or cited. The claim goes to the LLM as untrusted data, and any LLM error falls back to claim-only search. Switched on with `eval-retrieval --hyde`; kept in the product only if the ablation shows a gain.
- **2026-11-17: Reranker diagnosis is pending, not decided.** On the pilot set the reranker lowered Recall@8 (plain 57% to 46%). The reranker sees verbatim chunk text only, so it cannot tell company or year apart, and the boosts are re-applied on reranker scores that are on a different scale from RRF scores. Both are untested explanations. Until the per-claim ranks in the two 17 Nov result files are compared, the reranker stays a switch (`RERANK_MODEL`), not a conclusion.
- **2026-11-17: Defaults changed to hybrid + HyDE, reranker off.** `HYDE=true` and `RERANK_MODEL` unset are the defaults, from the pilot eval (HyDE: product Recall@8 80% to 87%; reranker: plain 57% to 46%). `with_hyde()` in `bootstrap.py` wraps the agent's retriever; `plain_rag` is left without HyDE because it models a plain RAG chatbot (business question 3). `eval-retrieval` takes `--no-hyde` and `--no-rerank` for ablations; result files get `_hyde` / `_norerank` in the name and record `hyde` and `hyde_model` in the config.

### 19 Nov: retrieval re-run after the evidence-span fix (hybrid, no HyDE, reranker off)

`eval/results/2026-11-19_retrieval.json`, 46 pilot claims, k=8.
- Product (filters): R@1 43%, R@3 70%, R@8 80%, MRR 0.561. Identical to 17 Nov, so the new
  spans changed nothing.
- Plain (no company filter): R@8 50% (was 57%), R@1 22% (was 28%), MRR 0.317 (was 0.368).
  Cause: the index grew from 34,697 chunks / 11 companies to 116,309 / 34 companies, so
  filterless search has more look-alike passages to lose to. Not a code change.
- Reading: the metadata filters matter more as the corpus grows (gap product vs plain is now 30
  points R@8, was 23). Plain numbers from 17 Nov are not comparable with later runs; always
  quote the index size next to them.

- **2026-11-20: `filings` table replaces "any chunk exists" as ingest bookkeeping.** One row per `(accession, chunker_version)`, the same key as chunks, so a future chunker version's rows sit beside the old ones while both chunk sets exist. `parse_hash` = SHA-256 of the `split_sections` output (section, title, each block's kind and text). Legacy chunks got rows from the chunks alone (no embedding); a legacy row is stamped with `parse_hash` only if re-chunking the cached document reproduces the stored chunk hashes, so the fingerprint never claims a parse the chunks didn't come from. Details in `docs/decisions.md` (20 Nov).
