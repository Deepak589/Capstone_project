# Experiments: what we tune, what we never tune

Goal: get the best accuracy we can **honestly**, and offer something competitors don't: a
**guaranteed false-supported rate**. A compliance buyer cares about a provable error ceiling, not a
leaderboard score.

Nothing here runs before the verifier exists (Sprint 2). Tuning starts in Sprint 3.

## 1. Fixed: never tuned

| Formula | Why it is fixed |
| --- | --- |
| False-supported rate, precision, recall, F1, macro-F1, bootstrap CI | They are definitions. Changing how a score is computed to raise it is gaming the score. |
| Growth `(cur - prev) / abs(prev)`, margin `metric / revenue`, ratios, differences | Accounting has one correct answer; covered by unit tests. |
| Q4 `= FY - (Q1 + Q2 + Q3)`, TTM `= FY + YTD_current - YTD_prior` | Same. |

## 2. Tunable: design choices

| Knob | Formula | Values to try |
| --- | --- | --- |
| Search fusion (RRF) | `score(d) = sum_i w_i / (k + rank_i(d))` | k in {10, 30, 60}; dense/sparse weights in {0.3/0.7, 0.5/0.5, 0.7/0.3} |
| Year boost | `score * (1 + beta * [chunk year == claim year])` | beta in {0, 0.1, 0.3, 0.5} |
| Number tolerance | match if `abs(claimed - true) <= tau` | tau = half a unit of stated precision vs 1% vs 2% for "about"/"nearly" |
| Confidence score | learned from evidence features (section 3) | instead of hand-picked weights |
| Abstain threshold | answer only if `conf >= t` | sweep t from 0 to 1; final t set by section 3, step 3 |
| Chunking | — | size, overlap; recursive vs section-aware vs table-aware |
| Metadata filters | relaxation ladder (PLAN.md section 5) | on vs off; ladder order |

## 3. Differentiator: a guaranteed error rate

1. **Learned confidence.** Logistic regression predicts "is this verdict correct?" from evidence
   features: exact XBRL match, period match, relaxation level used, number of agreeing sources,
   source kind (XBRL / 10-K / 10-Q / 8-K release). Simple, explainable, fast.
2. **Calibration.** Report expected calibration error (ECE) and a reliability plot, so "0.9
   confident" really means right about 90% of the time.
3. **Conformal risk control.** Choose the threshold `t` on a held-out calibration set so that,
   with 95% confidence, the false-supported rate on new claims is at most 5%. Claims below `t`
   go to the human review queue.
4. **Risk-coverage curve.** Plot % of claims answered automatically against the false-supported
   rate. One chart answers business questions 1, 2 and 5: how much is automated, at what risk,
   and which claim types still need a human.

## 4. Rules that keep the results honest

- **Three splits:** dev (tune), calibration (set `t`), test (report, touched once). The real-claim
  set is never used for tuning.
- **Split by company,** not by claim, so the same company's numbers never sit in two splits.
- **One knob at a time** against a frozen baseline (ablation), each with a 95% bootstrap interval.
  Overlapping intervals = no real difference; say so.
- **Log every run** to `filingcheck/eval/results/<date>_<name>.json` with config, `as_of` and git
  hash. Report how many configurations were tried, not just the best one.
- Fix seeds; a result that can't be reproduced doesn't go in a report.

## 5. When

| Sprint | Experiment work |
| --- | --- |
| S2 (23 Nov) | Evidence features logged on every verdict; dev / calibration / test split by company |
| S3 (7 Dec) | Experiment runner: grid from a YAML config, results table; retrieval knobs (RRF, year boost, chunking) |
| S4 (21 Dec) | Learned confidence, calibration, conformal threshold, risk-coverage curve; full ablation table |
| Final report | Guarantee statement + curve + ablations, with the number of configurations tried |

## 6. Log

| Date | Run | Config change | Dev FSR (95% CI) | Dev macro-F1 (95% CI) | Kept? |
| --- | --- | --- | --- | --- | --- |
| | | | | | |
