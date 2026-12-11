# FilingCheck: Progress Report 3 (Sprint 3, due 7 Dec 2026)

Deepak Katukuri (54009648). MSc Data Science capstone, Winter 2026/27.

> Every number below comes from the result files in `filingcheck/eval/results/`, from
> `docs/decisions.md`, `tasks/todo.md` or from `make check`.

## 1. Summary

Sprint 3 goal: hybrid retrieval, the router and verdict agents, citations, and the plain RAG
baseline, all run through the same eval. **Met for the core. Several side items slipped** (see
section 2).

On the held-out 252-claim candidate set (labels not yet signed), the full system
(`filingcheck_agent`) got **245/252 correct with 0 false Supported**, against **126/252** for the
plain RAG chatbot. On the 562 numeric claims (report 2), FilingCheck made 0% false Supported
against the plain LLM's 5.2%. A second agent design, corrective RAG (CRAG), was built and measured. It scored
231/252 at the same cost, so it was not adopted.

New since report 2: a FastAPI service and a local web UI. A reviewer pastes a draft and gets one
verdict per sentence with its citation. The API has key auth, a rate limit, parallel claims, a
database connection pool and streaming results.

## 2. Sprint 3 deliverables

| Deliverable (PLAN.md, Sprint 3) | Status |
| --- | --- |
| Filing text parser, section-aware chunker | Done. 41 companies, 636 filings, about 150,900 chunks |
| Hybrid retrieval: dense (BGE-M3, pgvector) + keyword, fused by RRF | Done. Same hard filters on both legs |
| HyDE, cross-encoder reranker | Done. HyDE on; reranker off (it lowered recall on the pilot) |
| MCP server (`filing_search`, `section_reader`, `xbrl_lookup`) | Done. Agent calls tools through it |
| Router + verdict agent (LangGraph), citation guards | Done (`filingcheck_agent`) |
| Plain RAG baseline | Done (`plain_rag`) |
| All three systems on one eval | Done on the candidate set (section 5) |
| CRAG alternative, measured | Done. Not adopted (section 6) |
| Reviewer API + local UI | Done, pulled forward from Sprint 4 (section 7). Not yet committed |
| Hand-labelled qualitative claim set (100–150) | **Not done.** The 116 qualitative rows in the candidate set stand in; unsigned |
| 8-K earnings releases (Exhibit 99.1) as a source | **Not done.** Moved to Sprint 4 |
| Red-team (prompt-injection) set, attack success rate | **Not done.** Moved to Sprint 4 |
| Calculator for growth and margins | **Not done.** These claims still abstain |
| Evidence-based confidence | **Not done.** Still a fixed threshold (≥ 0.7) |
| Failure breakdown | Partly. Each eval file counts misses by cause; not yet read from Langfuse traces |

Quality gate (8 Dec): **623 automated tests** (unit, integration on real Postgres and Redis,
smoke tests on the CLI and API), **98.0% coverage**, lint and type checks pass. Up from 581 at
report 2.

## 3. How a claim is checked

```
draft -> split into sentences (one claim each)
      -> numeric path: copy metric, period, amount; code compares with XBRL facts
      -> if the numeric path can't decide: research loop (max 6 steps, $0.05 cap)
           filing_search / section_reader / xbrl_lookup through the MCP server
      -> guards in code: quote must exist in a returned chunk, a second check must
         agree it backs the label, confidence >= 0.7, citation present
      -> verdict + citation, or Not Enough Info
```

- **The model never does arithmetic and never has the last word.** Code compares numbers, and
  code overrides any Supported or Refuted that has no valid citation.

- **Hard filters** (company, form, fiscal year set, `filed <= as_of`) are applied before search on
  both the dense and the keyword leg, so filings from the wrong company or a later date can't be
  cited.

## 4. Test sets

| Set | Claims | Status |
| --- | --- | --- |
| Template (numeric) | 562 | Frozen |
| Paraphrase (news-style) | 542 | Frozen; 55-row hand-check **unsigned** |
| Pilot | 46 | Used to find bugs, so not held out; hand-check **unsigned** |
| Silent (filings never mention it) | 19 | Hand-check **unsigned** |
| Golden candidate | 252 (116 qualitative, 136 numeric), 34 of 41 companies | Held out; hand-check **unsigned** |

The hand-check of these labels is still pending and is the first task of Sprint 4. Until it is
done, every number on the pilot, silent and candidate sets is a candidate number.

## 5. Results: three systems on the same claims

Claude Haiku 5.5, thinking off, `as_of` 2026-11-03, candidate set (252 claims, unsigned labels).
Files: `2026-11-19_plain_rag_goldcand_unsigned.json`, `2026-11-30_filingcheck_agent_3.json`.

| System | Correct | Macro-F1 (95% CI) | False Supported | Cost (252 claims) |
| --- | --- | --- | --- | --- |
| Plain LLM | Not run on this set | | 5.2% on the 562 numeric set | |
| Plain RAG chatbot (`plain_rag`) | 126/252 | 0.43 (0.39–0.47) | 0 | $0.16 |
| **FilingCheck (`filingcheck_agent`)** | **245/252** | **0.66 (0.65–0.66)** | **0** | **$0.13** |

Cost per claim for the full system is about **$0.0005**. 136 of the 252 claims replayed from the
cache, so a cold run costs more.

**Where each system loses claims** (counted in each result file):

| Cause | Plain RAG | FilingCheck |
| --- | --- | --- |
| Abstained without finding evidence | 81 | 0 |
| Retrieval miss (right passage not found) | 35 | 3 |
| Found the passage but refused to decide | 1 | 3 |
| Wrong verdict | 9 | 1 |

The agent also scored 46/46 on the pilot and 19/19 on the silent set (30 Nov re-run), with 0 false
Supported on all three sets.

Read with care: the candidate set is generated from the same filings it is checked against, the
labels are unsigned, and each figure is a single run. Real articles (Sprint 4) will be harder.

## 6. Experiment: corrective RAG (CRAG), not adopted

CRAG replaces the agent's open research loop with a fixed flow: read company and period from the
claim, search, grade each passage, rewrite the query once if nothing passes, then one verdict call.
It reuses the same numeric path and guards, so only the flow differs.

| Set | Agent | CRAG |
| --- | --- | --- |
| Silent (19) | 19/19 | 19/19 |
| Pilot (46) | 46/46 | 38/46 |
| Candidate (252) | 245/252, $0.133 | 231/252, $0.141 |

False Supported: 0 for both. CRAG's candidate misses: 12 refused after finding the passage, 8
retrieval misses, 1 wrong. The grading calls run on every claim, so a fixed flow did not save money.
**Decision:** keep the agent as the product; keep CRAG in the code as a measured alternative. The
first three CRAG runs were invalid (the eval hides company and period, so every claim abstained) and
are excluded.

## 7. Reviewer API and local UI (pulled forward from Sprint 4)

- **`POST /v1/check`**: takes a draft (up to 5,000 characters, 10 claims), returns per claim the
  verdict, confidence, rationale, citations and cost. A Next.js page on port 3001 shows the results.

- **`POST /v1/check/stream`**: sends each claim's result as soon as it finishes, so a reviewer sees
  the first verdict without waiting for the whole draft.

- **Access and spend control**: every check needs an API key; with no keys set, every check is
  refused. Rate limit of 10 checks per minute per key. The browser never holds the key: the UI's
  server adds it.

- **Throughput**: claims run in parallel (4 workers by default) and share one database connection
  pool. Building this found a real bug: concurrent claims were adding each other's token counts to
  their cost and spend cap. Fixed with a test written first.

- **Cache**: identical LLM calls replay from Redis. On 5 Dec it held 4,906 entries with an 81% hit
  rate during development runs.

Not done yet: a review queue for Not Enough Info claims, a store of past runs, and cloud deployment.

## 8. What went wrong, risks and next sprint

**Side items slipped.** The API and UI were built ahead of the 8-K source, the red-team set and the
calculator. The core product now runs end to end, but three Sprint 3 items move to Sprint 4.

| Risk | Mitigation |
| --- | --- |
| All eval labels beyond the template set are unsigned | Deepak signs the hand-check sheets first in Sprint 4 |
| Synthetic claims flatter the system | Real-article set (50–100 claims) in Sprint 4 |
| No prompt-injection measurement | Red-team set and attack success rate in Sprint 4 |
| Result files record a `-dirty` git hash | Commit before every eval run |
| Sentence splitter breaks after "U.S." | Add an abbreviation list and a test |
| Rate limit lives in one process | Move to Redis before running more than one API process |
| Scope guard gaps ("net cash", cloud-unit revenue, "Disney+") | Add these claims to the eval set |
| Golden set covers 34 of 41 companies | Rebuild across all 41 |

Sprint 4 (to 21 Dec): sign the labels, real-article set, 8-K source, red-team set, review queue in
the UI, deployment, and the full eval of all three systems on signed labels.

## 9. Use of AI tools

Claude Code (Anthropic) was used as a coding assistant under a test-first workflow, and drafted
this report from the project logs and result files. Paid eval runs were started only with
Deepak's go-ahead. Decisions made by hand include:

- keeping the agent as the product and CRAG only as a measured alternative

- building the reviewer API and UI before the 8-K source, so the product runs end to end

- parking the reranker diagnosis and keeping the reranker off

- approving each paid eval run and its spend cap

All numbers in this report come from the code and data, not from the AI.
