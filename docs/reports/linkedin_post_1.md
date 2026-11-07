DRAFT. Number is from the 100-claim sample run (3 Nov); update after the full run.

---

Week 2 of my MSc capstone: FilingCheck, a pre-publication fact checker for financial content.

The problem: compliance teams at investment advisers must back every number in their marketing
material with a source (SEC Marketing Rule). Today that means a person opening 10-Ks and 10-Qs by
hand, claim by claim.

What I built this sprint:
- Pulled 21,924 reported figures for 41 large US companies directly from SEC XBRL data, with
  fiscal year, quarter and period end kept explicit on every value
- Built a test set of 2,781 claims, including the kinds of mistakes that slip through review:
  a 2% error, millions stated as billions, a loss stated as a profit, last year's number given
  for this year
- Defined one headline metric: how often does the system say "Supported" when the claim is
  false? For a compliance reviewer, that is the error that matters.

First result: a plain LLM, asked without sources, wrongly approved 21% of false or
unanswerable claims in a 100-claim sample. It caught million/billion slips, but missed most
wrong-year numbers and small 2–3% errors.

Next: checking numbers against the filings in code (the LLM never does arithmetic), with a citation on every verdict.

#DataScience #FinTech #Compliance #LLM #SEC
