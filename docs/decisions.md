# Design decisions

One line per decision: date, decision, why.

- 2026-10-28: Ports and adapters architecture; domain depends only on Protocols in `domain/ports.py`. Keeps the core testable without live LLM/SEC calls and makes provider swaps a one-file change.
- 2026-10-28: Factories with a registry decorator (`LLMFactory`, `VerifierFactory`) in `bootstrap.py`. New providers and baselines are added without editing existing code; the eval runs all verifiers through one interface.
- 2026-10-28: `Verdict` model rejects Supported/Refuted without a citation. The "no evidence, no verdict" rule is enforced by the type, not by prompt wording.
- 2026-10-28: Pydantic frozen models for domain objects. Immutable values are safe to pass between agents and easy to compare in tests.
- 2026-10-28: Self-hosted Langfuse v2 in docker-compose (needs only Postgres). Langfuse Cloud's free tier is the fallback if local resources are tight.
- 2026-10-29: Test-driven development with three mandatory layers per feature (unit, integration, smoke), auto-marked by folder; live tests opt-in only. Coverage floor 85% enforced in CI.
- 2026-10-29: Domain error hierarchy; adapters translate SDK errors (e.g. Anthropic 429 -> `RateLimitedError`, 5xx -> retryable `LLMError`). Keeps dependency inversion intact and makes retry decisions explicit.
- 2026-10-29: Replaced class-level factory registries with `ProviderFactory` instances and a `Container`. Removes global mutable state that leaked between tests.
- 2026-10-29: SDK retries disabled (`max_retries=0`); retries will be a decorator applied only to `retryable` errors, so retry policy lives in one place.
- 2026-10-29: Security by architecture: verdicts are decided by code-checked evidence, not by the LLM, so a successful prompt injection can't produce a false Supported. Measured with a red-team set.
- 2026-10-31: SEC access is one `JsonFetcher` port with a decorator stack built in `bootstrap.build_sec_fetcher`: retry -> rate limit -> disk cache -> HTTP. Each behaviour is tested alone with a fake clock; the stack is integration-tested with a real disk cache.
- 2026-10-31: `SecHttpClient` only allows www.sec.gov and data.sec.gov (security: least privilege, no arbitrary URL fetch). 429/5xx/network errors are retryable; 404 and bad JSON are not.
- 2026-10-31: Disk cache writes atomically (temp file + rename) and never caches errors; corrupt entries are ignored and refetched.
- 2026-10-31: `SecCompanyResolver` loads the SEC ticker file lazily on the first `resolve()` and keeps it in two dicts (ticker, lowercase name). Constructors stay cheap, the file is fetched once per instance (SEC fair-access), and the disk cache covers new processes. "Not found" returns `None`, never raises; `.` in tickers maps to `-` (BRK.B = BRK-B).
- 2026-10-31: XBRL normalizer keeps a companyfacts value only if it is the current period of its own filing (end date = latest end in that accession) and is a full quarter or year. In SEC data `fy`/`fp` label the filing, not the value (the FY2024 10-K also holds FY2022 figures tagged fy=2024), so trusting them would put the wrong fiscal year on facts. YTD values and comparatives are dropped; Q4 is not reported by 10-Qs and is not derived yet. Duplicates: latest-filed wins; tag priority is per period because companies switch tags.
- 2026-10-31: `FactRepository` is a port that also satisfies `FactSource`, so stored facts and live SEC data are interchangeable to callers. Keyed on (cik, metric, fiscal year, fiscal period) so ingest can be re-run safely; a later filing replaces an earlier one, an older filing never overwrites a newer one (`WHERE EXCLUDED.filed >= facts.filed`).
- 2026-10-31: Postgres adapter uses psycopg 3, one connection per call, schema created with `CREATE TABLE IF NOT EXISTS` from the adapter. No pool and no Alembic until there is a second table or measurable overhead. Integration tests run in a separate `filingcheck_test` database so a test run can never wipe ingested data.
- 2026-10-31: Project Postgres is published on host port 5433, not 5432. A local Postgres on 5432 shadowed the container (`role "filingcheck" does not exist`). CI keeps 5432 and sets its own `DATABASE_URL`.
- 2026-11-01: Test-set builder is a pure function of (facts, seed): input sorted, one `random.Random(seed)`, so runs repeat exactly. Per sampled fact: true claim, wrong-number (x0.5-1.5, skipped if the rendered text would not change), wrong-period (another period's real value), and a true/false direction pair. One Not Enough Info claim per company asks about the year after its latest report (nothing in the data can answer it). Gold evidence rides on `LabelledClaim`, not on `Claim`, so the claim the verifier sees carries no answer.
- 2026-11-01: Scope is 41 large US non-financial companies in `config/companies.txt` (plain text, one ticker per line). Banks and insurers are out for now because their revenue tags differ from what the normalizer maps. Not yet checked against live SEC data: some tickers may return few facts.
- 2026-11-01: `ingest` keeps going when one company fails and reports every ticker in JSON; exit code 1 if any failed. `--dry-run` fetches and counts without touching the database. `main()` takes optional `fetcher` and `repo` so smoke tests run the real CLI with recorded data and no network.
- 2026-11-01: Test-set claims cover the last 3 fiscal years, counted back from each company's latest full year; older facts only serve as the prior-year side of direction claims.
- 2026-11-01: XOM replaced by SLB. The SEC ticker file now maps XOM to a new holding company (CIK 2115436, ExxonMobil Holdings Corp) with one 10-Q, while history stays under CIK 34088. Not a normalizer bug; successor-CIK handling is out of scope.
- 2026-11-01: `total_liabilities` exists for only 25 of 41 companies because 16 never tag a total `Liabilities` line. The normalizer keeps reported values only; a derived value (assets minus equity) would need a calculator step and two citations. Claims on those metrics are simply not generated.
- 2026-11-01: Not Enough Info claims are now one per sampled (metric, period type) per company, targeting the period after the latest stored one (367 of 2,396 claims at `--limit 10`, was 41). Only future periods are used, never "metrics the company doesn't report": 16 companies have no total-liabilities tag yet do report liabilities in the filing, so that label would be wrong.
- 2026-11-02: XBRL normalizer: a filing's period end is the latest end among the concepts we map, not among all us-gaap concepts. A single subsequent-event fact (e.g. a dividend declared after year end) dated later would otherwise drop every value in that filing without any error.
- 2026-11-02: Test sets take an `as_of` date (CLI `--as-of`) and use only facts filed by then. Gold labels depend on what was public; without a snapshot a Not Enough Info claim silently turns Supported when the next filing lands. The date is in the output summary and file name.
- 2026-11-02: One hard negative per sampled fact, chosen at random among those that apply and change the text: 2–3% error, million/billion slip, sign flip (income, cash flow, EPS only), basic vs diluted EPS swap. Real errors look like this; 0.5–1.5x errors don't. One per fact keeps the label mix from tilting further to Refuted.
- 2026-11-02: Negative income is worded "a net loss of $X" / "an operating loss of $X"; negative EPS as "-$1.23 per share". No direction claims when either value is negative, since "increased" between two losses is ambiguous.
- 2026-11-02: `eval/metrics.py`: false-supported rate = P(pred Supported | gold not Supported); macro-F1 over labels present; percentile bootstrap intervals (seeded); accuracy per perturbation kind. `blind(claim)` gives verifiers only id, text and type, so the full system can't skip extraction by reading gold fields.
- 2026-11-02: Plan change after red-team review: 8-K earnings releases become a source (S3), because articles precede XBRL by weeks and quote non-GAAP numbers; a 50–100 claim real-article set and a paraphrase layer move to S2; confidence becomes evidence-based; A2A dropped; public deployment moves up the cut order.
- 2026-11-02: Experiment rules in `experiments/experiment.md`: metrics and accounting formulas are never tuned; retrieval, tolerance, confidence and the abstain threshold are. The threshold is set by conformal risk control on a held-out calibration set to give a stated false-supported-rate guarantee. Splits are by company.
- 2026-11-03: `Verifier` returns a `Prediction` (label, confidence, citations, tokens, error), not a `Verdict`. A plain-LLM baseline has no sources, so under the `Verdict` citation rule it could only answer Not Enough Info and the comparison would mean nothing. The eval scores what each system asserts; the product still only shows `Verdict`s, whose rule is unchanged.
- 2026-11-03: Eval runner: verifier errors count as Not Enough Info (what the product would do) and are counted in `usage.errors`. Results go to `filingcheck/eval/results/<date>_<name>.json`, opened with mode `x` so an old run is never overwritten (a clash gets `_2`). The file holds config, test-set SHA-256, sample seed, git hash (`-dirty` if uncommitted) and every prediction.
- 2026-11-03: Before/after split uses the claim's period end against `LLM_TRAINING_CUTOFF` (env or `--cutoff`). The period end is a proxy for when the number became public (filings land 1–3 months later), so a period ending just before the cutoff may still count as "unseen".
- 2026-11-03: First live ingest: all 41 tickers succeeded (193–699 facts each; DIS lowest because its CIK starts with the 2019 Fox deal). Test set `seed42_limit10_asof2026-11-03`: 2,781 claims (793 Supported, 1,612 Refuted, 376 Not Enough Info).
- 2026-11-03: LLM calls go through `traced(cached(retrying(provider)))`, built in `bootstrap.build_llm`. Tracing is outermost so cache hits are traced too; the cache sits outside retry so a hit never waits on a backoff.
- 2026-11-03: `RetryingLLM` retries only `retryable` errors (429, 5xx, timeouts, schema-invalid output), 4 attempts, backoff 2/4/8 s. Permanent errors (4xx, missing key) fail at once.
- 2026-11-03: LLM cache is exact-match. The key is SHA-256 over model, every message, response schema, max_tokens and a cache version. Semantic (embedding-similarity) caching was rejected: "$391.0B" and "$391.5B" embed almost identically, so a Refuted claim could get a cached Supported. Errors and schema-invalid output are never cached. Hits are flagged `cached` and counted in eval `usage.cache_hits`, so cost per document stays honest.
- 2026-11-03: Redis stores the LLM cache: one cache shared by CLI runs, Sprint 4 API workers and containers; `maxmemory 512mb` + `allkeys-lru` bounds memory; append-only file keeps it across restarts. Published on host port 6380 (same reason as Postgres on 5433). SEC responses stay in the disk cache: 5–10 MB raw files that rarely change belong on disk, not in RAM.
- 2026-11-03: Redis fails open: any Redis error is logged and treated as a miss (0.5 s connect/read timeout, no client retries), so an outage costs money, never a check. `REDIS_URL` unset = no cache layer. A circuit breaker is not added yet; with Redis hung each LLM call pays up to ~1 s extra.
- 2026-11-03: Anthropic prompt caching deferred to Sprint 3: the plain-LLM prompt (~100 tokens) is below the minimum cacheable prefix. It pays once tool definitions and filing passages form a long shared prefix.
- 2026-11-03: Tracing via Langfuse v2 SDK (matches the v2 server in docker-compose; SDK v3 needs server v3). `Tracer` port gains `generation()` for LLM calls (model, input, output, tokens, latency, cache flag, error). Tracer is a no-op unless both `LANGFUSE_*` keys are set. SDK errors are swallowed; the SDK flushes in the background and at exit.
- 2026-11-03: Compose fix: Langfuse waited only for its DB container to start, not to accept connections, so migrations failed and it exited. It now waits for a `pg_isready` healthcheck.
- 2026-11-03: Structured LLM output uses the API's structured outputs (`messages.parse(output_format=Model)`), not "respond with JSON" in the prompt. Found on the first live run: with thinking off, Sonnet 5.5 wrote its reasoning before the JSON, so ~80% of answers failed to parse and were retried 4x. The API adds ~190 input tokens of schema overhead (~$0.002/claim total). LLM cache version bumped to 2 so answers from the old request shape are not reused.
- 2026-11-03: `LLMPort.complete(thinking=False)` maps to `{"type": "between_tools"}` (Sonnet 5.5's thinking-off; `disabled` is a 400 there). The plain-LLM baseline uses it: a plain chatbot answer, cheapest, and thinking can't eat the 300-token cap. Part of the cache key.
- 2026-11-04: Two Postgres containers on purpose: `db` (pgvector image) holds FilingCheck data; `langfuse-db` holds only Langfuse's own tables. Langfuse runs its own migrations, either can be wiped without touching the other, and moving to Langfuse Cloud deletes two services and nothing else. Both use the `pgvector/pgvector:pg16` image (Langfuse ignores the extension), so only one Postgres image sits on disk; plain `postgres:16` cost ~520 MB extra.
- 2026-11-06: Eval result files in `filingcheck/eval/results/` are committed (were gitignored). They are small JSON (~50 KB per 100 claims) with no secrets, and every number in a report must trace to a file in git. The test sets they point to stay in `data/` (not committed); the stored test-set SHA-256 ties each result to its exact input.
- 2026-11-07: Default LLM switched from Sonnet 5.5 to Haiku 5.5 (user's call, cost: $0.10/$0.50 vs $2/$10 per 1M tokens). The thinking-off value is chosen per model: Sonnet 5.5 needs `between_tools` (`disabled` is a 400), Haiku 5.5 takes `disabled`. The 3 Nov baseline was Sonnet 5.5; results from the two models are not comparable, so baselines and the full system must run on the same model.
- 2026-11-14: Manual ingest kept (the 2026-11-09 freshness entry, now in `docs/rag.md`, stands). Real-time index updates are a later upgrade, not dropped: if added, every query keeps the `filed <= as_of` filter so eval runs stay repeatable. Q4 numbers come from XBRL (FY − 9-month YTD) in Sprint 2 and from 8-K press-release text in Sprint 3.
- 2026-11-15: Non-template eval set for 23 Nov = paraphrase set (review T10); the 50–100 real-article set moves to Sprint 4 with the real-article test. Sonnet 5.5 rewrites each template claim in a seeded news style; code (`application/paraphrase.py`) drops any rewrite that moves the amount (same digits and scale only, no rounding or hedges, so 2–3% hard negatives can't round into the truth), sign/loss wording, fiscal period, EPS basis, direction, or adds numbers or negations. Dropping is safe; a silently changed gold label is not. Direction claims name only the later period plus "year over year", so the two periods can't be swapped. Output is frozen (`--out` must not exist) with source/output/prompt SHA-256 in a manifest, and a 10% hand-check CSV for Deepak.
- 2026-11-15: Sprint 2 numeric verifier built lean (`application/check_numeric.py`, verifier key `filingcheck`): text screens → one LLM extraction (copy only) → code grounding → company resolver → XBRL facts filed ≤ `--as-of` → rounding rule or direction → verdict + XBRL citation, else Not Enough Info with a typed `NeiReason` in `rationale`. Value and direction claims only; growth %, ratios, TTM/YTD, Q4 derivation and the guard chain are deferred (they abstain). The design doc was not edited: it stays as reference (see tasks/lessons.md 2026-11-15).
- 2026-11-15: Company resolution lets the LLM propose a ticker for a short name ("Boeing" → BA), but code accepts it only if the text itself contains that ticker or a distinctive word of the SEC name. Exact-match-only would abstain on almost every news sentence; an unchecked LLM ticker could compare against the wrong company.
- 2026-11-15: Rounding rule: Supported when the filed value rounds to the stated figure (|diff| ≤ half the last digit, inclusive); sign must agree. Trailing integer zeros ("$10,900 million") are ambiguous precision: a match only at the coarse precision abstains instead of Refuted. No extra hedge allowance yet ("about $95B" for 94.93 already matches by rounding).
- 2026-11-15: A year without "fiscal"/"calendar" counts as the fiscal year only if the company's fiscal years end in December; otherwise Not Enough Info (Apple's "2024" is ambiguous). "Calendar" always abstains this sprint.
- 2026-11-17: Run-level spend guard on `eval` (from RAG_dev `UsageMeter`, its $20 sweep bill). `--max-usd` (default $5) stops before the call that would cross the cap; after 10 claims it extrapolates and stops if the whole run is projected over the cap. Cost = tokens x `LLM_PRICE_PER_MTOK`, cached answers cost 0. A stopped run exits 2 and writes no result file, because a partial run would be scored as the whole set. The result records `max_usd` and `usage.cost_usd`. Per-claim cap for the agent is in `docs/agent.md`.
- 2026-11-17: Failure attribution in every eval result (`eval/attribution.py`, from RAG_dev `crag_eval`): each claim gets `correct`, `error`, `answered_wrong`, `retrieval_miss`, `refused_on_hit` (abstained although the gold quote was retrieved) or `abstained` (gold evidence is XBRL). Verifiers that retrieve (`filingcheck_agent`, `plain_rag`) return the passages they saw in `Prediction.seen`; the runner saves chunk ids only, not texts.

RAG decisions moved to `docs/rag.md`; agent decisions to `docs/agent.md` (2026-11-17).

## 19 Nov 2026: Opus 5.5 pre-check of the hand-check sheets

Decision: `scripts/opus_judge.py` has `claude-opus-5-5` label all three hand-check sheets, writing
`<sheet>.opus_judge.csv` beside each. It never fills the human columns (`label_correct`,
`label_still_correct`). Why: Opus is a second opinion that lets Deepak read the disagreements
first, not a sign-off. The same model family wrote and now judges the claims, so agreement is
not independent proof; the advisor reviewed the first run and asked for the checks below.

Method: silent = claim plus 12 passages retrieved from that company's 10-K for the named fiscal
year (filters set from the sheet), verdict silent / supported / contradicted. Pilot = claim plus
the stored gold quote, relation supports / contradicts / neither, compared with the label in
code. Paraphrase = original vs paraphrase, same meaning yes/no.

Results (tokens only, no Opus price in the table; ~195k input / 13k output for the main run):
- Silent 19/19 agree (re-run with the year and form filter; same). Retriever-independent check
  (`scripts/silent_sanity.py`, SQL only): all 19 named 10-Ks are indexed (196-731 chunks). The
  rarest claim words are absent, or never appear together (Chrome + divest, spin off + gaming,
  hospital + build: 0 chunks). Limit: "silent" means not found in the indexed text.
- Paraphrase 55/55 agree. Negative control: 21 planted errors (number, scale, direction,
  period) on 12 rows, 21 caught.
- Silent control: 6 claims the filing states, 4 caught as not silent. The 2 misses are my
  control's fault: those claims come from 10-Q facts and the judge only sees the 10-K, so
  "silent" is right for them. Treat 4/4 valid controls as caught.
- Pilot 43/46 agree. The 3 disagreements are all "supported" rows. Checked against the full
  chunk: Oracle (gold-32f32f34ba-s) and Salesforce (gold-b93b807890-s) have a truncated evidence
  span; the full passage does state the claim, so the label stands and the stored quote needs
  extending. Meta (gold-6f1c14a6b9-s): the quote covers mobile-OS challenges only; the claim
  adds carriers, handset makers and browsers, so the label is doubtful. Needs a human.
Still open: the pilot judge cannot see company, period or accession; a code check that each
quote's chunk belongs to the claim's filing is not written.

### 19 Nov 2026: pilot gold evidence spans fixed (5 rows)

All 3 Opus disagreements were evidence-span problems, not wrong labels. Meta: the full chunk
does say "if our relationships with such third parties deteriorate, our user growth,
engagement, and monetization could be adversely affected", just in a different sentence from
the stored quote, so the earlier "doubtful label" note was wrong. Extended spans (all verbatim
from the chunk): Oracle -s/-r (through "continued demand for our software offerings"),
Salesforce -s/-r (the revenue-recognition bullet), Meta -s (the "Such actions may adversely
affect ... could be harmed" passage). Labels and claim text unchanged. Opus re-run: pilot 46/46.
The pre-fix files are kept as `gold_pilot_..._asof2026-11-03.v1.*` and the manifest records both
sha256 values, because the 17-18 Nov eval results cite the old sha (verifiers never read the
evidence text, so their numbers stand; the retrieval eval matches by chunk, and the new spans
sit in the same chunks). Data files are gitignored.

### 19 Nov 2026: agent prompt rule for direction flips

The agent labelled a claim Supported while citing a quote that says the opposite direction
(pilot gold-0a440dd100-r); only the quote check saved it. Added one prompt rule (opposite
direction in the cited quote/XBRL value -> refuted, not supported) rather than letting the
check's verdict set the label, so a second Haiku call never overrules the agent. Measured:
pilot 46/46 (was 45/46), silent 19/19 (unchanged), false Supported 0 on both. Details in
`docs/agent.md`.

### 19 Nov 2026: unsigned golden candidate set

`build-goldset --with-numeric --exclude <pilot>` composes the two existing builders: qualitative
claims from `make_gold_claims` (Sonnet, filing passages) and numeric rows from `build_test_set`
(XBRL, no LLM), at most one per company per kind (true, wrong number, wrong period, direction) so
each company weighs the same. Before writing, every row is checked against the stores, not the
generator: a filing quote must be verbatim (`strpos`, case kept) in a stored chunk of that
accession and company; an XBRL citation must equal a stored fact (accession, concept, value,
period). Any failure writes nothing. Not Enough Info rows are left out: they carry no evidence.
Pilot passages are excluded so the set stays held out from the prompt tuning above.

### 19 Nov 2026: numeric-path scope guard (deterministic, no LLM)

The numeric path decided two qualitative candidate rows as Supported at confidence 1.0: a
Merck product-line claim (Januvia/Janumet sales) checked against total company revenue, and a
Walmart "rose mainly because ..." claim where only the direction was checked. The CIK filter
was fine; the gap was scope. Two regexes in `domain/claim_text.py` (`SUB_SCOPE`: segment,
division, product line, brand, region/geography, "sales of <non-$>"; `CAUSAL`: because, due
to, driven, mainly, attributable to ...) screen the text before the extraction call and abstain
as `sub_company_scope` / `causal_clause`, which the agent hands to the research loop. Kept as
text screens next to the existing ones, not a guard-chain class: `domain/guards.py` from
PLAN.md does not exist and two regexes don't need one. Tuned to fire on 0 of 12,316 numeric
claims in `data/testsets` (template + paraphrase), checked by a unit test. Known ceiling: a bare
brand with no scope word or cause ("Januvia sales fell") still reaches the extractor.

### 20 Nov 2026: scope guard checks that the metric is "bare", not a word list of brands

A brand lexicon would always be behind real articles. Instead, once the company is resolved, the
words right before the metric must be the company's own name/ticker or generic words, then a
closed set of link words; any other word ("iPhone", "automotive", "data center") means a sub-
company scope and the claim goes to the research loop. Fails closed: an unseen verb or no metric
wording abstains. Runs after extraction because the eval strips the company from the claim; it
adds no LLM call. Cost on 13,342 numeric rows: 1 abstention ("Magic Kingdom's top line").
"International Business" is excluded with a lookahead in the pre-LLM regex, which can't know the
company yet. Details and remaining gaps in `docs/agent.md`.


### 20 Nov 2026: filings with no "Item" heading are indexed whole; 0 chunks is a failure

The 19 Nov ingest reported INTC 16 filings / 0 chunks, GE 16 / 0 and MCD 4 / 0 with no error.
Cause: Intel, GE and McDonald's (10-K only) list "Item N." only in a cross-reference index table
at the end; the body has no Item or PART heading line. `split_sections` then kept nothing (the
"text outside sections" pass started at the first heading, and there was none), and
`ingest_text` counted a filing with 0 chunks as ingested. Nothing was stored, so `has_filing`
was not fooled. Fix: with no heading at all the whole document is one `other` section (cover
page included); a filing that still yields 0 chunks goes to `failed` as "accession: no text
chunks extracted" and the CLI exits 1. Every `failed` entry now carries its reason. Re-chunking
all 599 stored filings from cache gives identical chunk hashes except one ORCL 10-Q
(0001564590-23-003413, 229 stored vs 221), which the pre-fix parser also gives: an older
parser revision, not this change. Known ceiling: these filings get no section boost; mapping
the cross-reference index to sections is not built. HON's FY2024 10-K had the same 0-chunk
failure and is not re-ingested yet (`ingest-text --tickers HON`).


### 20 Nov 2026: a `filings` table records what was parsed, so stale or empty parses are queryable

Before this, "some chunk exists for this accession" was the only ingest bookkeeping, so a filing
that parsed to 0 chunks (INTC, GE, MCD, HON) left no trace in the database. Now each filing gets
a `filings` row (PK `accession, chunker_version`, matching the chunk key) written in the same
transaction as its chunks, with `parse_hash`, `n_blocks`, `n_chunks` (recounted from stored rows).
- **`parse_hash` fingerprints our parser's output, not the filing.** EDGAR filings are immutable,
  so a changed hash for the same accession means our parser (or our cache) changed. It hashes the
  `split_sections` output, not just the raw blocks as first planned: both the 0-chunk bug and the
  one-row-heading fix lived in `split_sections`, and a blocks-only hash would have missed them.
- **Decision rule:** stored filing re-parsed from the local cache (no download, no embedding).
  Same hash and count -> skip. Different -> `stale`, listed in the JSON log with exit 0: stale
  chunks are still real filing text from an earlier parse, and failing the run after every parser
  tweak would make routine ingest noisy. Exit 1 stays for failures. `--refresh` deletes and
  re-writes the filing's chunks and row in one transaction (embedding happens first, so a failure
  anywhere leaves the old chunks). No cached copy -> skipped unchecked.
- **Backfill without re-embedding:** rows for the 635 legacy filings came from the chunks table
  (`INSERT ... SELECT ... GROUP BY`). A legacy row gets a `parse_hash` only if re-chunking the
  cached document reproduces the stored chunk hashes; otherwise it stays NULL and is `stale`.
- **`ingest-text --audit`:** per ticker, filings listed on EDGAR vs rows vs stored chunks, with
  `missing` and `stale` lists. Run on the real index: 636 listed, 635 rows, 634 verified, 1 stale
  (ORCL 10-Q 0001564590-23-003413, the older-parser case noted above), 1 missing (HON FY2024 10-K
  0000773840-25-000010). HON was then ingested with plain `ingest-text --tickers HON` (682 chunks,
  all `other`: no Item headings, like Intel); the other 150,268 chunks are byte-identical.
  ORCL is not refreshed (needs a decision: `--refresh` would re-embed it under the current parser).

- **2026-11-30: CRAG grader tested, not adopted.** `filingcheck_crag` (`agents/crag.py`): fixed flow of
  scope (company, year, period read from the claim text) -> search -> grade each passage (correct /
  ambiguous / incorrect) -> one query rewrite and retry if none kept -> one verdict call -> the agent's
  own guards. Same numeric path and guards, so only retrieval grading and the fixed flow differ. Haiku
  5.5, `as_of` 2026-11-03, one run each: silent 19/19 (agent 19/19), pilot 38/46 (46/46), candidate
  231/252 (245/252, unsigned). False Supported 0 for both. Cost about the same ($0.141 vs $0.133 on
  candidate): the scoping and grading calls are added to every claim, so a fixed flow did not save money.
  Candidate misses: 12 refused-on-hit, 8 retrieval misses, 1 wrong answer. Kept as an experiment, not
  used in the product; the agent stays the full system. No separate grade cache: the Redis LLM cache
  already replays identical grading prompts. First CRAG runs (`crag.json`, `_2`, `_3`) abandoned: the
  eval blinds claims to text, so company and period were missing and every claim abstained.

- **2026-12-04: local UI + API.** `filingcheck/api/app.py` (FastAPI) and `web/` (Next.js, port 3001; Langfuse
  owns 3000). `POST /v1/check` splits the draft into sentences (regex, `application/split_draft.py`), runs
  `filingcheck_agent` per claim, returns label, confidence, rationale, citations, cost. Code overrides the
  model: Supported/Refuted with no citation becomes Not Enough Info; a `FilingCheckError` on one claim
  abstains that claim only. Capped at 10 claims and 5,000 characters per request (spend bound). The
  verifier is built on first request (embedding model load), not at import. CORS allows only the local UI.
  No run store, auth or review queue yet (Sprint 4). Claims run one after another.

- **2026-12-04: API ready to scale out.** (1) **Auth:** every check needs `X-API-Key` matching one of
  `API_KEYS` (comma-separated, `.env`); none set means every check is refused, not open. Health and CORS
  preflight stay open. The browser never holds the key: `web/app/api/check/route.ts` is a server-side proxy
  that adds it (`FILINGCHECK_API_KEY` in `web/.env.local`); a `NEXT_PUBLIC_` variable would ship it to every
  visitor. (2) **Rate limit:** sliding 60 s window per API key (`API_RATE_PER_MIN`, default 10), keyed on the
  key, not the IP, because behind a load balancer every IP is the balancer's. In-process, so N processes
  allow N x the limit; move it to Redis before running more than one. (3) **Parallel claims:** one app-wide
  thread pool (`CLAIM_WORKERS`, default 4) caps concurrent claims across all requests; results keep
  document order. This exposed a real bug: the per-claim `TokenMeter` was shared, so concurrent claims
  added each other's HyDE tokens to their cost and spend cap (test: 115 vs 52 tokens). Its counts now live
  in a ContextVar, one per claim run. The embedder and reranker serialise model calls (fast tokenizers fail
  when shared across threads). (4) **Connection pool:** one `psycopg_pool` (`DB_POOL_MAX`, default 10, keep
  >= workers) shared by the fact repository and chunk store in the agent; checked before use so a Postgres
  restart does not hand out dead connections. CLI and eval keep one connection per call. (5) **Streaming:**
  `POST /v1/check/stream` sends NDJSON events (start, one per claim as it finishes with its index, done with
  totals); every event goes through the same no-citation guard. NDJSON over SSE because the UI posts a
  body and a header, which EventSource cannot. If the client leaves, claims not yet started are cancelled;
  a running claim finishes.

- **2026-12-10: latency logged, warm start, no prompt caching.** Every eval prediction and API claim
  now records `latency_s` (eval `usage.latency_s` has median and max; API totals give the document's wall
  time). 3-claim run with the LLM cache off (`2026-12-10_latency3.json`, Haiku 5.5): text claims 13.4 s
  (first, includes 5.6 s embedding-model load) and 5.4 s; number claim 2.5 s. A warm text claim is ~98% LLM
  wait: 2 agent steps, 1 HyDE, 1 quote check, about 1-2 s each in series; filtered search 0.07-0.14 s.
  Fixes: the API builds the verifier and runs one encode at startup (`warm=True`, startup ~7 s, first
  request no longer pays it); `build_embedder` returns one shared model per name. Prompt caching not
  added: system prompts are 90-390 tokens, below the cache minimum; the bulk of input is tool results.
  Next lever, unmeasured: drop HyDE in the agent (saves ~1 s per search, cost 7 recall points on pilot).

- **2026-12-10: HyDE kept.** Same 3 claims, cache off, HyDE off (`2026-12-10_latency3_nohyde.json`) vs on
  (`latency3.json`): all 3 correct both ways; warm text claim 5.2 s vs 5.4 s; cost $0.0022 vs $0.0023. The
  HyDE call itself takes ~1.1 s, but Claude's own call-to-call variation is about as large (the number
  claim, which never runs HyDE, took 1.1 s vs 2.5 s), so 3 claims show no reliable saving. HyDE stays on:
  it gave +7 points Recall@8 on the pilot. A 46-claim HyDE-on run (`pilot_hyde_true.json`, $0.051, median
  7.3 s/claim) exists; its HyDE-off pair was stopped (3-claim limit).

- **2026-12-10: user accounts + landing page.** Accounts live in FastAPI + Postgres (`users`,
  `sessions` in `adapters/storage/users.py`, behind a `UserStore` port), so the rules sit in pytest, not
  in Next.js or a hosted service. Passwords: stdlib scrypt (N=2^14, r=8, p=5, OWASP minimum), salted,
  parameters kept in the hash; no new dependency. Sessions are opaque random tokens stored as sha256
  (logout revokes at once, a leaked table can't be replayed), not JWT. The Next.js server keeps the
  `X-API-Key`; the session token sits in an httpOnly, SameSite=Lax cookie and is forwarded as `Bearer`.
  Checks need a session and are rate limited per user, not per shared web key; login is 5 tries/min per
  email, and unknown email vs wrong password get the same 401 and the same hashing work. Open sign-up,
  no email verification or password reset yet. With the store wired, the API has no key-only access for
  per-document API customers. Landing page at `/` uses real filed figures; <5% false-supported is shown
  as a target. Checker moved to `/app`.
- **2026-12-10: BGE-M3 as an optional service.** `filingcheck/api/embed_service.py` holds the model;
  `HttpEmbedder` (behind the existing `Embedder` port) calls it when `EMBED_URL` is set, else the
  model loads in-process as before. Requests are not routed by need at the front door: only the agent
  knows mid-claim whether it will search, so the API calls the service per `filing_search`. The
  service reuses `SentenceTransformerEmbedder`, so vectors match the stored chunks (cosine 1.0 in the
  integration test), and the reply names its model: a mismatch is refused. Measured on localhost, 20
  single queries: 19.7 ms in-process vs 20.6 ms via the service (median). Worth turning on only with
  2+ API replicas; the service has no auth, so it must stay on the private network.
- **2026-12-11: Docker + k3s deploy.** One `Dockerfile` with `api` and `embed` targets plus
  `web/Dockerfile` (Next.js standalone); manifests in `deploy/k8s/base` and an `aws` overlay for
  domain + Let's Encrypt. k3s on one EC2 machine, not EKS (no control-plane fee, same manifests later).
  Linux installs CPU-only torch from PyTorch's index (`[tool.uv.sources]`; torch made a direct
  dependency so the source applies): PyPI's Linux wheels pull GBs of CUDA. The embed image bakes BGE-M3
  at the pinned revision used for the stored vectors (container vs local cosine 1.0). NetworkPolicies:
  default deny, then ingress -> web -> api -> embed/db only. api stays at 1 replica (in-process rate
  limits). Tested on a local k3d cluster: sign-up, check stream, logout/401, web blocked from embed and
  db. Measured: embed 841 MiB, api 144 MiB, web ~38 MiB, so the earlier "several GB per API pod"
  estimate was too high.
- **2026-12-12: filing Q&A ("Ask a filing" tab).** A reviewer convenience next to claim checking, not
  part of the evaluated system. `POST /v1/ask` (ticker + question) answers only from the company's
  latest stored 10-K/10-Q (`filings` row with chunks): hybrid search inside that one filing plus its
  XBRL facts, formatted in code. Same rules as verdicts: sources are data, no LLM arithmetic, a passage
  quote must appear in its passage (checked in code), no valid citation = "not found". No HyDE (the
  question is already a query; saves a call). Same API key, login and per-user rate limit as checks.
  "Latest" is only as fresh as the last `ingest-text` run. Browser test: AAPL Q3 FY2026 answer with
  3 quotes + XBRL revenue, $0.0007; off-topic question abstained; unknown ticker 422.
- **2026-12-12: history, account page, app shell.** Each user's checks and questions are stored in a
  `history` table (full draft, verdicts, citations, cost; JSONB) so they can be reopened. Drafts are
  unpublished client content, so: only the owner can read them (every query scoped by user_id), the
  user can delete one entry or all, and deleting the account deletes the history (ON DELETE CASCADE).
  No automatic expiry yet. A failed history write is logged and never fails the check. Account page:
  usage this month (counted from history, so deleted entries stop counting), change password (needs
  the current one; other sessions signed out), sign out everywhere, delete account (password + typed
  email). Password confirmations share the login rate limit. The signed-in app now uses the landing
  page's light palette with a sidebar (Check, Ask, History, Account) instead of the system dark theme.
  Next 16: each page checks the session and blocks (`instant = false`); the layout only streams the
  email inside Suspense, because a blocking fetch in the layout still failed instant validation.
- **2026-12-12: Not a claim, filing_metadata tool, plain NEI reasons.** (1) One LLM call per draft
  marks sentences with no checkable statement (opinions, questions, transitions) as Not a claim:
  greyed out, never verified, outside the totals and the 10-claim cap. Two code rules limit a wrong
  call, since a hidden real claim is as bad as a false Supported: a sentence with a digit, "$" or "%"
  is never sent and always checked; any LLM failure checks every sentence. Test-set evals do not use
  the draft splitter, so they are unchanged. (2) `filing_metadata` reads form, fiscal period, period
  end and filing date from the `filings` table (one row per accession). Each row has a chunk id and
  a text line, so the agent cites it like a passage and the existing quote guard checks it. The
  agent prompt changed, so cached agent eval runs no longer replay for free; numbers reported so far
  predate this tool. (3) The web app maps each Not enough info code to a plain sentence
  (`web/app/app/reasons.ts`); a pytest fails if a backend code has no entry.
