# FilingCheck: Progress Report 1 (Sprint 1, due 9 Nov 2026)

Deepak Katukuri (54009648). MSc Data Science capstone, Winter 2026/27.

> DRAFT. Remaining **[TODO]**: the AI-use note (section 9). Data numbers come from
> the live ingest on 3 Nov 2026; baseline numbers come from the 100-claim run on 3 Nov 2026.

## 1. Product in one paragraph

FilingCheck checks financial drafts before they are published. A compliance reviewer, analyst or
editor submits a draft, and FilingCheck checks each factual claim against the company's SEC
filings. Each claim gets **Supported**, **Refuted** or **Not Enough Info**, with the exact source
cited. The first buyer is the compliance team at a US investment adviser: the SEC Marketing Rule
206(4)-1 requires those teams to substantiate every material fact in marketing material.

## 2. Sprint 1 goal and status

Goal: real SEC data in a database, a labelled claim set to measure against, and a first baseline
for comparison.

| Deliverable | Status |
| --- | --- |
| SEC access (ticker resolver, XBRL company facts), rate-limited, cached, retried | Done |
| XBRL normalizer: 10 core metrics with explicit fiscal year, fiscal period and period end | Done |
| Fact store (Postgres) and ingestion of 41 companies | Done, live run 3 Nov |
| Labelled test set with easy and hard false claims and an `as_of` snapshot | Done |
| Eval metrics: false-supported rate, macro-F1, 95% bootstrap intervals, per-error-type accuracy | Done |
| Plain-LLM baseline and eval runner (one command writes a dated result file) | Done; 100-claim sample run 3 Nov, full 562-claim run next |
| Filing list per company (submissions) | Moved to Sprint 3, where filing text is needed |

Quality gate: 207 automated tests (unit, integration against real Postgres, CLI smoke tests),
97% code coverage, lint and type checks all pass.

## 3. Data

Scope: 41 large US non-financial companies across sectors (`config/companies.txt`). Banks and
insurers are excluded for now because their revenue is reported under different tags.

Live ingest on 3 Nov 2026: all 41 companies succeeded, with no errors. The SEC rate limit (under
10 requests per second) and local caching were respected.

| Measure | Value |
| --- | --- |
| Facts stored | 21,924 (42 company IDs: 41 in scope, plus ExxonMobil's old CIK from before it was swapped out) |
| Facts per company | 193 (Disney, whose CIK starts in 2019) to 699 (Netflix) |
| Latest filing date | 30 Oct 2026 |
| Forms | 10-Q 16,112; 10-K 5,423; 8-K 250; amendments 139 |

Metric coverage (companies with at least one value):

| Metric | Companies |
| --- | --- |
| Revenue, net income, EPS basic/diluted, total assets, cash | 42 |
| Operating cash flow | 41 |
| Operating income | 35 |
| Total liabilities | 27 (the rest never tag a total line) |
| R&D expense | 25 (many companies don't report R&D) |

Gap: 10-Qs do not report Q4, and quarterly cash flow is year-to-date only. Q4 values are not
derived yet; this will be added when a claim needs it.

## 4. Test set

Claims are generated from XBRL facts with a fixed seed. The set is frozen at an `as_of` date, so
a Not Enough Info claim can't quietly become Supported when the next filing lands.

`seed42_limit10_asof2026-11-03`: **2,781 claims** from 41 companies, covering each company's
last 3 fiscal years.

| Label | Claims |
| --- | --- |
| Supported | 793 |
| Refuted | 1,612 |
| Not Enough Info | 376 |

| How the claim was made | Claims | What it tests |
| --- | --- | --- |
| True | 793 | Baseline correctness |
| Wrong number (x0.5–1.5) | 410 | Easy errors |
| Wrong period (another period's real value) | 409 | Wrong-year mistakes, common in filings that repeat text |
| Direction (increase / decrease) | 383 | Comparisons |
| Small error (2–3%) | 163 | Hard: realistic typo-level errors |
| Million / billion slip | 145 | Hard: unit errors |
| Sign flip | 81 | Hard: loss stated as profit |
| Basic vs diluted EPS swap | 21 | Hard: wrong metric variant |
| Period not yet reported | 376 | Must abstain |

The test set is skewed towards Refuted, so the headline metric is the false-supported rate, not
accuracy. A smaller 562-claim set (`limit2`) is used for cheap baseline runs.

## 5. Measurement

- **Headline: false-supported rate.** Of the claims that are false or unanswerable, how many did
  the system call Supported? Target for the full system: under 5%. A false Supported is the
  costliest error for a compliance reviewer.
- Also: macro-F1 over the three labels, accuracy per error type, and tokens and cost per claim.
- Every number carries a 95% bootstrap interval, because 41 companies is a small sample.
- Systems see only the claim text, never the gold metric, period or value.
- Results are split before and after the LLM's training cutoff, because a plain LLM may simply
  remember a famous company's past figures.
- Each run is saved as a dated file with its configuration, a test-set checksum and the git hash.
  Old runs are never overwritten.

## 6. First baseline: plain LLM

The "just ask a chatbot" option: claim text in, label out, no sources. The system can't cite
anything, so none of its answers would pass FilingCheck's own rule (no citation, no verdict).
The eval scores the label anyway, so the comparison is fair.

Run on 3 Nov 2026: Claude Sonnet 5.5, extended thinking off, a random sample of 100 claims (seed
42) from the 562-claim set. Result file: `filingcheck/eval/results/2026-11-03_plain_llm_sample100.json`.

| Metric | Value (95% CI) |
| --- | --- |
| False-supported rate | **21.4%** (12.5–30.7%) |
| Macro-F1 | 0.58 (0.48–0.67) |
| Before vs after cutoff, false-supported rate | Not measured: the model's training cutoff is not published, so the split was left off rather than guessed |
| Tokens and cost per claim | ~509 input + ~137 output tokens per claim; 0 failed calls. $0.56 for 100 claims (~$0.0056 per claim, from the Anthropic console) |

Accuracy by claim type (small groups, read as direction only):

| Claim type | n | Accuracy |
| --- | --- | --- |
| True | 30 | 47% |
| Wrong number | 13 | 46% |
| Wrong period | 14 | 43% |
| Small error (2–3%) | 8 | 38% |
| Direction | 13 | 69% |
| Period not yet reported | 13 | 100% |
| Million / billion slip, sign flip, EPS swap | 9 | 100% |

What this means for the business case:
- A plain chatbot approves about 1 in 5 false or unanswerable claims, four times the 5% target. A
  compliance reviewer could not rely on it.
- It also misses more than half of the true claims, so it would not save review time either.
- It catches gross errors (unit slips, sign flips) but not the realistic ones: wrong year and
  small misstatements. These are the cases FilingCheck's XBRL lookup is built for.
- The model writes confident rationales quoting figures from memory, with no source. That is the
  failure the "no citation, no verdict" rule exists to block.

Limits: 100 claims gives wide intervals (the false-supported rate could be anywhere from 12% to
31%). The full 562-claim run is the next step. The sample run was made on code
with uncommitted changes, which the result file records.

## 7. Decisions this sprint (full log in `docs/decisions.md`)

- XBRL values are trusted only for the current period of their own filing. SEC `fy`/`fp` labels
  describe the filing, not the value, so trusting them would mislabel years.
- ExxonMobil was replaced by SLB: the SEC ticker file now points XOM at a new holding company
  with almost no history.
- Hard false claims (2–3% errors, unit slips, sign flips, EPS swaps) were added, because real
  mistakes look like these, not like 50% errors.
- Systems return a scored prediction; the product shows only citation-backed verdicts.

## 8. Risks and next sprint

| Risk | Mitigation |
| --- | --- |
| Synthetic claims are checked against the same XBRL they come from | 50–100 hand-labelled claims from real articles in Sprint 2 |
| Articles quote press-release and non-GAAP numbers before XBRL exists | 8-K earnings releases added as a source in Sprint 3 |
| Timed reviewer test falls over the holidays | Recruit 3–5 reviewers and fix dates by 23 Nov |

Sprint 2 (to 23 Nov): claim extraction, period resolver, calculator, XBRL lookup tool, numeric
verdicts with citations, and the number-rounding rule. Done when numeric claims get cited verdicts
and beat the plain LLM on the false-supported rate.

## 9. Use of AI tools

**[TODO: Deepak to confirm and complete.]** Claude Code (Anthropic) was used as a coding assistant.
It wrote code and tests under a test-first workflow and drafted this report from the project logs.
Decisions made by hand include:
- scope and company list
- the false-supported rate as the headline metric
- how baselines are scored (prediction vs cited verdict)
- **[TODO: add others]**

All numbers in this report come from the code and data, not from the AI.
