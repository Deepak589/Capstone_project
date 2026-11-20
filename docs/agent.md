# Agent architecture

How the LangGraph agent `filingcheck_agent` checks a claim. The retrieval tools it calls are described in `docs/rag.md`; the numeric verifier it starts from is in `docs/decisions.md` (15 Nov entries).

## Current design

```
claim -> numeric verifier (`filingcheck`)
   confident -> verdict + XBRL citation
   abstains as metric_unknown / unsupported_claim / extraction_failed
     / sub_company_scope / causal_clause (scope guard: text screens before any LLM call,
       plus a bare-metric check once the company is resolved, no extra LLM call)
      -> research loop (max 6 steps, stops when the claim's cost reaches the dollar cap): each step = one typed action
         filing_search | section_reader | xbrl_lookup | answer
         tools run through an MCP client (in-memory transport)
      -> guards in code -> verdict + citation, else Not Enough Info
```

- Precision, period and company abstentions stay abstentions; they do not go to the research loop.
- **Code:** `agents/claim_agent.py`, `tools/filing_tools.py`, `tools/mcp_server.py`.

## Status (17 Nov 2026)

- Built and unit/integration tested (397 tests passing on 16 Nov). Not yet run on a real claim.
- Spend cap built 17 Nov. Not built: `mcp-serve` stdio command for outside clients.
- Eval of `filingcheck_agent` and `plain_rag` on a qualitative set needs the hand-checked golden set first.

## Decision log (moved from decisions.md)

- 2026-11-12: MCP server moves from stretch to Sprint 3 core: it wraps the RAG tools (`filing_search`, `section_reader`, `table_parser`, `xbrl_lookup`) and the LangGraph agent calls them through an MCP client. Hybrid retrieval + RRF and qualitative claims always ship. Cut order is now production hardening, cloud deployment, React UI.
- **Agent steps are structured outputs, not native tool-use blocks.** Each step returns one typed action (`filing_search`, `section_reader`, `xbrl_lookup` or `answer`); code runs the tool through an MCP client and passes the result back as data. This reuses the LLM port with its cache, retry and tracing unchanged, so agent runs replay from the cache and unit tests script them with `QueuedLLM`. Cost: no parallel tool calls in one turn. Switch to native tool use if steps per claim become the cost driver.
- **MCP over an in-memory transport for the agent.** Same protocol path as stdio (list tools, call tool, structured results, tool errors) without a subprocess per claim. Tool rules (resolved company, at most 3 years, `as_of`) live in `FilingTools`, so an outside MCP client gets the same limits.
- **Guards in code decide, not the model.** A supported/refuted answer needs a citation whose chunk a tool returned in this run and whose quote is in that chunk's text (case and whitespace ignored, at least 20 characters), and confidence >= 0.7. Otherwise Not Enough Info. Only numeric abstentions that mean "not a metric value" (`metric_unknown`, `unsupported_claim`, `extraction_failed`) go to the research agent; precision, period and company abstentions stay abstentions.
- **`filingcheck_agent` is a separate verifier name.** `filingcheck` keeps meaning the numeric path, so the 15 Nov result files stay comparable.
- **2026-11-17: Per-claim spend cap in code.** Before each research step the agent compares the claim's cost so far (numeric tokens included, tokens x the model's price from `LLM_PRICE_PER_MTOK`) with `MAX_COST_PER_CLAIM_USD` (default $0.05). At or over the cap it makes no further LLM call and abstains with `spend_cap`. A cap can overshoot by one call, because cost is known only after a call returns. A model with no price entry raises `ConfigurationError` when the agent is built, so the agent never runs uncapped. `Prediction` now carries `steps`, `tool_calls` and `cost_usd`, so both caps are in every result file.
- **2026-11-17: Known cost.** Each qualitative claim first pays for the numeric verifier's extraction call before reaching the research loop. It belongs in the cost-per-document figure (business question 4); it is not changed.
- **2026-11-17: Text-path guard gap.** The guards prove the cited quote exists in a chunk a tool returned; they do not prove the quote supports the claim. A real quote from a nearby passage plus confidence >= 0.7 can pass as Supported. The pilot gold has stated and contradicted claims only, so the "filing is silent" case is unmeasured. `data/testsets/gold/silent_pilot_asof2026-11-03.jsonl` (19 Not Enough Info claims, no keyword match in any indexed chunk of the company, hand-check CSV beside it) is the first measurement. No new guard until the agent's score on it is known.
- **2026-11-17: Agent search uses HyDE by default** (see `docs/rag.md`). Each `filing_search` costs one extra Haiku call and about 1.4 s. HyDE runs inside the tool, so its LLM is wrapped in `MeteredLLM` and shares a `TokenMeter` with the agent: the meter's tokens count toward the spend cap, `cost_usd` and the prediction's token totals, and the agent resets it at the start of each claim.
- **2026-11-17: Agent predictions carry `seen`** (every passage a tool returned, even on an abstention), so the eval can tell `retrieval_miss` from `refused_on_hit`. This is the check on whether a CRAG-style grader is worth adding: RAG_dev's grader cut false refusals but was also its top loss bucket. Add one only if `refused_on_hit` or `retrieval_miss` dominate the agent's misses.
- **2026-11-17: First agent run, 19 silent claims (`2026-11-17_agent_silent.json`, Haiku 5.5, as_of 2026-11-03; claims not yet hand-checked).** 16 of 19 correct Not Enough Info. 0 false Supported. **3 answered Refuted** (Microsoft "spin off gaming", Alphabet "divest Chrome", J&J "build a hospital chain"), all at confidence 0.8. In each, the agent's own rationale says no passage mentions the claim, then treats that absence as a contradiction, and it cites a real quote from an unrelated passage, so the code guards pass it. This is the guard gap noted above, now measured: a quote that exists is not a quote that contradicts. Cost: $0.029 for 19 claims (about $0.0015 per claim, 2-3 LLM steps, 1-2 searches); 0 errors.
- **Next fix (not built):** (1) prompt: absence of a mention is Not Enough Info, never Refuted; (2) a cheap second check in code's path: one Haiku call that sees only the claim and the cited quote and answers supports / contradicts / neither, and anything but a match to the answer's label becomes Not Enough Info. Test both on these 19 and the 46 pilot claims. `plain_rag` has not been run on the silent claims yet.
- **2026-11-17: Live-run bug fixed.** The API rejected the 15-field step schema ("Schema is too complex", 400), and the error escaped as an ExceptionGroup. Step arguments are now one JSON string and `verify()` re-raises the real `FilingCheckError`.


### 17 Nov: quote-vs-claim check (fix for false Refuted)

The first agent run on the 19 silent claims gave 3 false Refuted: the agent cited a real but
unrelated quote and refuted on absence. Code guards only proved the quote exists. Two fixes:
(1) prompt rule: a filing that never mentions the claim is silent, answer Not Enough Info;
(2) guard step: a second Haiku call sees only the claim and the cited quotes (not the agent's
rationale) and answers supports / contradicts / neither. Supported needs "supports", Refuted
needs "contradicts"; anything else, or an unusable reply, becomes Not Enough Info
(`quote_does_not_back_label`, `quote_check_failed`). It runs after the code guards, so it
only costs a call when a verdict would otherwise ship. It also guards false Supported.

Results (`eval/results/2026-11-17_agent_silent_checked.json`, `_agent_pilot_checked.json`):
- 19 silent claims: 19/19 correct (was 16/19), false-supported 0, cost $0.034.
- 46 pilot claims: 45 correct, 1 refused_on_hit, false-supported 0, cost $0.055, errors 0.
- Caveat: silent gold labels are not hand-checked yet; the pilot has 1 over-abstention to
  inspect (open the row in the result file). One run each, so no confidence claim beyond this.

### 18 Nov: plain_rag baseline vs agent (same sets, Haiku, as-of 2026-11-03)

| Set | Verifier | Correct | Macro-F1 | False Supported | Cost |
|---|---|---|---|---|---|
| silent 19 | plain_rag | 19/19 | 1.00 | 0 | $0.012 |
| silent 19 | agent | 19/19 | 1.00 | 0 | $0.034 |
| pilot 46 | plain_rag | 32/46 (14 retrieval_miss) | 0.55 | 0 | $0.030 |
| pilot 46 | agent | 45/46 (1 refused_on_hit) | 0.66* | 0 | $0.055 |

*Agent F1 as reported (CI 0.64-1.0); pilot is mostly numeric claims where the agent's XBRL path decides.
Read: silent set does not separate them (plain RAG abstains by default). On the pilot the agent's
gain comes from the numeric path plus tools; plain RAG loses 14 claims to retrieval. Gold rows not
hand-checked, one run each, 46 claims: report as pilot only.

### 19 Nov: the pilot's one refused_on_hit (gold-0a440dd100-r, Microsoft direction flip)

The agent found the exact gold quote ("may increase our cost of revenue and lower our operating
margins") and answered **supported** at 0.9, while its own rationale said the claim reverses the
direction. The claim says "lower cost of revenue, raise margins". The quote check returned
"contradicts" (re-tested 3 times on the gold quote), which did not match "supported", so the
guard downgraded to Not Enough Info. Without the check this would have been a **false Supported**.
So the check caught a real error, and the cost is one abstention instead of a Refuted.
Open: the agent mislabels direction flips. Possible fix: prompt line "if the quote says the
opposite, the label is refuted", or let the check's verdict set the label (contradicts -> refuted).
Do not do the second without measuring: it would let a Haiku call overrule the agent.

### 19 Nov: direction-flip prompt rule (fix for gold-0a440dd100-r)

One line added to the agent's rules: if the cited quote or XBRL value states the opposite
direction of the claim (increase vs decrease, up vs down, higher vs lower, above vs below), the
label is refuted, not supported. The silence rule is unchanged (silence is still Not Enough
Info). No guard change: the quote check still has to agree with the label. Test-first
(`test_system_prompt_says_an_opposite_direction_quote_is_a_refutation`).

Same flags as the 17 Nov runs (Haiku 5.5, as-of 2026-11-03), `--max-usd 1`, one run each:

| Set | Before (17 Nov) | After (19 Nov) | False Supported | Cost after |
|---|---|---|---|---|
| pilot 46 | 45/46 (1 refused_on_hit), F1 0.66 | 46/46, F1 1.00 | 0 -> 0 | $0.053 (1 cache hit) |
| silent 19 | 19/19 | 19/19 | 0 -> 0 | $0.028 (0 cache hits) |

- Only label change on either set: gold-0a440dd100-r, Not Enough Info -> **Refuted** at 0.93;
  the quote check agreed ("contradicts"). No guard downgrades left on either set.
- Pilot file sha changed since 17 Nov (evidence spans fixed); claim text and labels are
  identical to the `.v1` file, checked in code. Results: `2026-11-19_agent_pilot_dirflip.json`,
  `2026-11-19_agent_silent_dirflip.json`.
- Caveat: the pilot was used to find this bug, so 46/46 is not a held-out number. Gold rows are
  still unsigned. The golden candidate set (below in `tasks/todo.md`) is the held-out check.

### 19 Nov: first run on the unsigned golden candidate set (252 rows, held out from the pilot)

Haiku 5.5, as-of 2026-11-03, `--max-usd 1`. Labels are **unsigned** (no human check yet), so these
are candidate numbers only. Files: `2026-11-19_agent_goldcand_unsigned.json`,
`2026-11-19_plain_rag_goldcand_unsigned.json`.

| Verifier | Correct | Macro-F1 | False Supported | Cost |
|---|---|---|---|---|
| filingcheck_agent | 241/252 | 0.65 | 2/144 non-supported (1.4%, CI 0-3.9%) | $0.158 |
| plain_rag | 126/252 (81 abstained, 35 retrieval_miss) | 0.43 | 0 | $0.156 |

- Agent: numeric rows 136/136; qualitative 105/116 (8 abstentions, 1 false Refuted, 2 false Supported).
- **Both agent false Supported come from the numeric path (0 agent steps, confidence 1.0), not
  the research loop:**
  - gold-b3831531a4-r (Merck): "combined sales of Januvia and Janumet increased in Q2 2023" was
    checked against total company revenue (15.0B vs 14.6B). A product-level claim was mapped to
    the company revenue metric.
  - gold-709682e73d-r (Walmart): "operating cash flow rose ... mainly because operating income
    grew and it bought more inventory". The direction is true; the false part is the cause,
    which the numeric path ignores.
  Both are numeric-verifier scope gaps (product-level metric, causal clause). Fixed below.
  Correction: an earlier chat report blamed a missing CIK filter for the Merck row. Wrong: the
  CIK filter worked (Merck's own revenue was used); the claim's scope (one product line) was the
  problem. That wording was not in this file or `tasks/todo.md`.

### 19 Nov: numeric-path scope guard (fix for the 2 candidate false Supported)

Before the extraction call, `NumericVerifier` abstains when the text names a sub-company scope
(`SUB_SCOPE`: segment, division, product line/category, brand, region or country, "sales of
<not a $ amount>") or a cause (`CAUSAL`: because, due to, driven, mainly, attributable to, as a
result of, reflecting ...). Reasons `sub_company_scope` / `causal_clause` are in `HANDOFF`, so
the agent researches the claim in the filings instead. Deterministic, no LLM call; it also saves
the extraction call on those claims. Fires on 0 of 12,316 numeric claims across `data/testsets`
(unit test). Fires on 42/252 candidate rows, 11/46 pilot, 2/19 silent (all qualitative).

Same flags as the runs above (Haiku 5.5, as-of 2026-11-03, `--max-usd 1`), one run each:

| Set | Before | After | False Supported | Cost after |
|---|---|---|---|---|
| candidate 252 (unsigned) | 241/252, F1 0.65 | 245/252, F1 0.66 | 2 -> 0 | $0.133 (136 cache hits) |
| pilot 46 | 46/46 | 46/46 | 0 -> 0 | $0.051 |
| silent 19 | 19/19 | 19/19 | 0 -> 0 | $0.028 |

- Candidate numeric rows 136/136 -> 136/136; qualitative 105/116 -> 109/116.
- Label changes, all on guard-fired rows (no other row changed): gold-b3831531a4-r (Merck)
  Supported -> Refuted; gold-709682e73d-r (Walmart) Supported -> Refuted; gold-709682e73d-s
  Not Enough Info (extraction_rejected) -> Supported; gold-f864ab19e2-r (Cisco) Not Enough Info
  (extraction_rejected) -> Refuted. No row newly abstained.
- Boeing gold-27e989222e-s/-r and Merck gold-03a30f5a63-r were right by accident before
  (segment/product claim vs company revenue); they are still right, now via cited MD&A quotes.
- Caveats: labels unsigned; the ingest of 9 more tickers was running during the run (agent
  search is filtered by company, so only DIS/MCD rows could see new chunks); one run each.
- Not covered: a bare brand name with no scope word or cause (no product lexicon).

### 20 Nov: scope guard, second pass (brand / business-line qualifiers)

An independent probe of 52 claims found 11 brand/business misses ("iPhone sales", "AWS operating
income", "Tesla's automotive revenue"), 4 causal misses (bare on/as/given/following) and 3 false
catches ("offset", "largely in line", "International Business Machines").
- New `scoped_metric` (`domain/claim_text.py`), run in `NumericVerifier` after the company is
  resolved (the eval strips the company from the claim, so it can't run before extraction; no
  extra LLM call, the extraction tokens are still counted). Every mention of the extracted
  metric in the claim's first clause must be preceded only by the company's own name/ticker and
  generic words (total, net, fiscal, Q2, 2024...), then start of text, `, ; :`, a dollar amount,
  or a closed set of link words (of, in, posted, reported...). Brackets, quotes, `/`, `.` and a
  cashtag `$` are skipped. Any other word, digit or symbol ("iPhone", "Model 3", "(GCP)",
  "U.K.") is a qualifier -> `sub_company_scope` -> research loop. No metric wording at all also
  abstains (fail closed).
- `CAUSAL`: on/as/given/amid only before a change adjective, following only before a deal;
  bare "offset" and "largely in line" removed. `SUB_SCOPE`: "international business" no longer
  fires on "International Business Machines" (lookahead; the pre-LLM regex can't know the
  company, so other names still trip it: 0 of our 41 tickers, 171 of 10,423 SEC titles, e.g.
  "T-Mobile US", "Yum Brands", "Hilton Worldwide"; safe, they abstain).
- Probe, pure-function level with the company and metric assigned by hand: 11/11 brand and 4/4
  causal misses caught. Of the 24 probe "plain" rows, 21 pass every screen; 19 of the 21 that
  name a metric also pass `scoped_metric`. Deliberate catches: "Costco's membership fee revenue"
  and "Meta's free cash flow" (not company revenue / operating cash flow) and "UnitedStates
  Steel" (misspelled name). Probe claims that name no company still end as `company_unresolved`
  in the verifier, not in research. One brand case is tested through `verify`.
- Offline: on 13,342 numeric rows (gold metric + SEC name) the check fires on 1 row,
  `DIS-revenue-2024Q2-dir-sup` (paraphrase "the Magic Kingdom's top line"), which the numeric
  path had right before; accepted. Regex changes: 0 of 13,569 rows changed.
- Agent re-run (same flags as 19 Nov, `eval/results/2026-11-20_agent_*_scopeguard2.json`):
  candidate 245/252, pilot 46/46, silent 19/19, false Supported 0, identical to 19 Nov row by
  row. $0.21 for the three runs. The eval sets hold no brand claims, so this shows no
  regression only. The run used the version before the digit/symbol fix; offline, the final
  version abstains on 0 of the 137 rows those runs decided on the numeric path. The 19 Nov runs
  started before the 19 Nov ingest finished, so the index differs between the two runs.
- Still open: a qualifier after the metric ("revenue at the cloud unit"; pilot
  gold-dc6bcb025e-r "cash, cash equivalents, and marketable securities" is decided against XBRL
  cash, right by luck); causal "as <noun> outweighed ..."; a brand made from the company name
  ("Disney+"); generic words are shared across metrics, so "net cash", "total cash" and "net
  assets" pass as bare though they are different metrics.
