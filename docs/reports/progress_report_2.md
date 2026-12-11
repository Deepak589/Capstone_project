# FilingCheck: Progress Report 2 (Sprint 2, due 23 Nov 2026)

Deepak Katukuri (54009648). MSc Data Science capstone, Winter 2026/27.

> DRAFT. Remaining **[TODO]**: the AI-use note (section 9) and the four unsigned hand-check
> sheets (section 4). Every number below is read from the result files in
> `filingcheck/eval/results/` or from `tasks/todo.md`, `docs/agent.md` and `docs/rag.md`.

## 1. Summary

Sprint 2 goal: numeric claims get verdicts with XBRL citations and beat the plain LLM on the
false-supported rate. **Met.** On the same 562 template claims, FilingCheck's numeric path made
**0 false Supported** against the plain LLM's **5.2%**; on 542 news-style paraphrases, **0%**
against **5.4%**. Every FilingCheck miss is an abstention, not a wrong verdict.

Sprint 3 work was pulled forward from 16 Nov: filing-text retrieval, the MCP server, and the
LangGraph agent that handles claims the numeric path can't. On a held-out 252-claim candidate
set (labels not yet signed) the agent got 245/252 right with 0 false Supported; a plain RAG
baseline got 126/252.

## 2. Sprint 2 deliverables

| Deliverable (PLAN.md, Sprint 2) | Status |
| --- | --- |
| Claim extractor (LLM, structured output) | Done. One Haiku call that only copies text; code checks every field against the claim |
| Period resolver: fiscal vs calendar years, quarters | Done. TTM, YTD and Q4 not derived yet: those claims abstain |
| Calculator: growth, margins, ratios | Deferred. These claims abstain (Not Enough Info) |
| Numeric verdict path with XBRL citations | Done (`application/check_numeric.py`, verifier `filingcheck`) |
| Number tolerance (rounding) rule | Done, in `docs/decisions.md` and unit-tested |
| Paraphrase layer (news-style rewrites, label kept) | Done. 542 of 562 rewrites kept; 10% hand-check pending |
| Tool registry (`xbrl_lookup` etc.) | Done as an MCP server (pulled into Sprint 3 design) |
| Guard chain: citation, quote check, confidence | Done in the agent (section 6) |
| Evidence-based confidence | Not done. Confidence is still a fixed threshold (≥ 0.7) |
| Contract tests shared by all verifiers | Not done |
| Red-team (prompt-injection) test set | Not done. No attack success rate yet |
| Real-claim set v1 (50–100 article claims) | Moved to Sprint 4 on 15 Nov; paraphrase set used instead |
| Reviewers for the timed test recruited by 23 Nov | **[TODO: Deepak, status]** |

Quality gate (22 Nov): **581 automated tests** (unit, integration on real Postgres and Redis,
CLI smoke), **98.0% coverage**, lint and type checks pass. Up from 207 tests at report 1.

## 3. How the numeric path works

```
claim -> text screens (scope, cause, unsupported forms)
      -> 1 LLM call: copy metric, period, amount from the text
      -> code: resolve company, period; parse amount and precision
      -> XBRL facts filed on or before as_of
      -> rounding rule or direction check -> verdict + XBRL citation
      -> otherwise Not Enough Info with a typed reason
```

- **The LLM never decides the verdict or does arithmetic.** It copies text; code compares numbers.

- **Rounding rule:** Supported when the filed value rounds to the stated figure (within half the
  last digit). The sign must agree. "$10,900 million" has unclear precision, so a match only at
  the coarse precision abstains instead of Refuting.

- **Loss wording:** the amount and sign come from the claim text, not the LLM's copy, so a
  dropped minus can't turn a sign error into Supported (found and fixed in the first full run).

- **Scope guard (19–20 Nov):** claims about a segment, product, brand or region ("iPhone sales",
  "AWS operating income") and claims with a cause ("because inventory grew") skip the numeric
  path and go to the research agent. Added after the candidate set exposed 2 false Supported.

## 4. Test sets

| Set | Claims | Source | Status |
| --- | --- | --- | --- |
| Template (`seed42_limit2`) | 562 | Generated from XBRL | Frozen, `as_of` 2026-11-03 |
| Paraphrase | 542 | Sonnet 5.5 rewrites of the template set; code rejects any rewrite that changes amount, sign, period, EPS basis or direction | Frozen; 55-row hand-check **unsigned** |
| Pilot | 46 | Mostly numeric, with filing evidence spans | Used to find bugs, so not held out; hand-check **unsigned** |
| Silent | 19 | Not Enough Info claims the filings never mention | Hand-check **unsigned** |
| Golden candidate | 252 (116 qualitative, 136 numeric), 34 companies | Built and validated against the stores; 0 overlap with the pilot | Held out; hand-check **unsigned** |

**[TODO: Deepak signs the four hand-check CSVs.]** Until then every number on the pilot, silent
and candidate sets is a candidate number.

## 5. Results: numeric path vs plain LLM

Claude Haiku 5.5, thinking off, `as_of` 2026-11-03. Result files:
`2026-11-08_plain_llm_haiku_full.json`, `2026-11-15_plain_llm_haiku_paraphrase.json`,
`2026-11-15_filingcheck_haiku_{template,paraphrase}_2.json`.

| Set | System | False-supported rate (95% CI) | Macro-F1 (95% CI) |
| --- | --- | --- | --- |
| Template, 562 | Plain LLM | 5.2% (3.1–7.4%) | 0.51 (0.47–0.55) |
| Template, 562 | **FilingCheck** | **0%** | 1.00* |
| Paraphrase, 542 | Plain LLM | 5.4% (3.2–7.8%) | 0.49 (0.45–0.54) |
| Paraphrase, 542 | **FilingCheck** | **0%** | **0.99 (0.98–1.00)** |

*Template F1 1.00 is circular: the claims were made from the same XBRL facts FilingCheck looks
up. Quote the paraphrase number. The real-article set (Sprint 4) is the honest test.

Accuracy by claim type, paraphrase set:

| Claim type | n | Plain LLM | FilingCheck |
| --- | --- | --- | --- |
| True | 152 | 20% | 99% |
| Wrong number | 81 | 59% | 99% |
| Wrong period | 80 | 56% | 100% |
| Direction | 73 | 62% | 100% |
| Small error (2–3%) | 38 | 58% | 100% |
| Period not yet reported | 79 | 97% | 100% |
| Million / billion slip | 26 | 96% | 96% |
| Sign flip | 9 | 67% | 89% |
| Basic vs diluted EPS swap | 4 | 75% | 100% |

What this means:

- The plain LLM confirms only 1 in 5 true claims, so it would not save a reviewer any time.

- FilingCheck closes the realistic errors (wrong year, 2–3% misstatements) that the plain LLM
  misses about 4 times in 10.

- Wording does not matter much to the plain LLM's scores, but 16% of its answers (88/542) flip
  between two wordings of the same fact: its verdicts are noisy.

- Before vs after the model's training cutoff (30 Jun 2026): the plain LLM's false-supported rate
  is 7.0% on older periods and 0% on newer ones (template set), which fits memorised figures for
  older periods. FilingCheck is 0% on both.

Cost: FilingCheck uses about 1,530 input + 80 output tokens per claim (one extraction call),
against about 510 + 110 for the plain LLM. Most of the input is the fixed system prompt; prompt
caching (not yet on) would cut it.

## 6. Pulled forward from Sprint 3: retrieval and agent

Built test-first between 16 and 20 Nov:

- **Filing text index:** 10-K and 10-Q text split into sections and chunks, BGE-M3 embeddings in
  pgvector. 41 companies, 636 filings, about 150,900 chunks.

- **Hybrid search:** dense + keyword (Postgres full-text) legs with the same filters, fused by RRF,
  plus HyDE (on) and a cross-encoder reranker (switch, off).

- **MCP server** with `filing_search`, `section_reader`, `xbrl_lookup`.

- **LangGraph agent** (`filingcheck_agent`): numeric path first; claims it can't handle go to a
  research loop (max 6 steps, $0.05 per claim cap). Guards in code: the cited quote must exist in a
  chunk the tools returned, a second Haiku call must agree the quote supports or contradicts the
  claim, and confidence must be ≥ 0.7. Otherwise Not Enough Info.

- **`plain_rag` baseline:** one search over all companies, one LLM call, no filters or tools.

Retrieval on the 46 pilot claims (company and period filters, k = 8): Recall@8 80% hybrid,
**87% with HyDE**; without the company filter 57%. The reranker lowered recall on this set; the
cause is not yet diagnosed, so it stays off. These are ceilings: the claims were written from the
passages they're checked against.

Candidate set, 252 claims (unsigned labels), Haiku 5.5:

| System | Correct | Macro-F1 (95% CI) | False Supported | Cost |
| --- | --- | --- | --- | --- |
| `plain_rag` | 126/252 | 0.43 (0.39–0.47) | 0 | $0.16 |
| **`filingcheck_agent`** | **245/252** | **0.66 (0.64–0.66)** | **0** | $0.13 (136 cache hits) |

- Agent: numeric rows 136/136, qualitative 109/116. `plain_rag` loses most claims by abstaining
  or not finding the passage.

- Bugs found by these runs and fixed (each with a test written first): false Refuted when the
  filing was silent (19 silent claims: 16/19 to 19/19); a direction flip marked Supported (caught
  by the quote check); 2 false Supported on the numeric path from product-level and causal claims
  (fixed by the scope guard, 2 to 0).

## 7. Decisions this sprint (full log in `docs/decisions.md`, `docs/agent.md`, `docs/rag.md`)

- Numeric verifier built lean: value and direction claims only; growth %, ratios, TTM/YTD and Q4
  abstain instead of guessing.

- Paraphrase set replaces the real-article set for 23 Nov; the real-article set moves to Sprint 4.

- Agent steps are structured outputs, not native tool calls, so runs replay from the cache.

- Guards in code decide the verdict, not the model. A quote that exists is not enough: a second
  check must agree it backs the label.

- Defaults: hybrid + HyDE, reranker off, decided by the pilot ablation.

- New `filings` table with a parse hash, so a parser change can be audited and refreshed safely.

## 8. What went wrong, risks and next sprint

**Planning overrun.** 9–15 Nov went on plan rewrites and two review rounds with no product code.
Rule since then: one short design per sprint, at most one review, then build.

| Risk | Mitigation |
| --- | --- |
| All eval labels beyond the template set are unsigned | Deepak signs the four hand-check sheets before report 3 |
| Synthetic claims flatter the system | Real-article set (50–100 claims) in Sprint 4; quote paraphrase numbers, not template |
| Result files record a `-dirty` git hash | Commit before every eval run |
| No prompt-injection measurement yet | Red-team set and attack success rate in Sprint 3 |
| Scope guard gaps: "revenue at the cloud unit", "net cash", "Disney+" pass as company-level | Add brand claims to the eval set when real articles arrive |
| Golden set covers 34 of 41 companies; INTC, GE, MCD, HON chunks have no section labels | Rebuild across 41; map cross-reference index to sections |
| Timed reviewer test falls over the holidays | Recruit 3–5 reviewers and fix dates now |

Sprint 3 (to 7 Dec): 8-K earnings releases (Exhibit 99.1) as a source, the hand-labelled
qualitative claim set, red-team set, evidence-based confidence, calculator for growth and
margins, and a failure breakdown from Langfuse traces. Done when the full system and both
baselines run through the same eval and report 3 shows the top two fixes.

## 9. Use of AI tools

**[TODO: Deepak to confirm and complete.]** Claude Code (Anthropic) was used as a coding assistant
under a test-first workflow, and drafted this report from the project logs and result files.
Paid eval runs were started only with Deepak's go-ahead. Decisions made by hand include:

- keeping MCP, hybrid retrieval + RRF, HyDE and the reranker as core, decided by ablation

- moving the real-article set to Sprint 4

- **[TODO: add others]**

All numbers in this report come from the code and data, not from the AI.
