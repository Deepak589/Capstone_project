Attach: linkedin_post_3_workflow.png

---

Sprint 3 of my MSc capstone: FilingCheck now checks the words in financial content, not just the numbers.

Quick recap: compliance teams must back every factual claim in their marketing with a source (SEC Marketing Rule). FilingCheck reads a draft, checks each claim against the company's SEC filings, and returns Supported, Refuted or Not Enough Info, with the exact filing and passage cited.

How it works (diagram below):
→ The draft is split into individual claims
→ Number claims go to code: the reported figure is looked up in SEC XBRL data and compared. The LLM never does arithmetic.
→ Everything else goes to an AI agent. It first filters the index (150,000+ passages, 636 filings, 41 companies) down to the right company, filing type and fiscal years, using only filings published before the check date. Then it runs hybrid search (meaning + keywords) over those few thousand passages.
→ Guards in code have the final say: the quoted passage must really exist in the filing, a second check must agree it backs the verdict, and no citation means Not Enough Info

Results on 252 test claims (labels still being hand-checked):
• Full system: 245/252 correct, 0 false approvals
• A plain RAG chatbot on the same claims: 126/252
• Cost: about $0.0005 per claim

Lesson I didn't expect: I also built a more structured "corrective RAG" design that grades every retrieved passage. It sounded better on paper but scored lower (231/252) at the same cost. Measuring beat guessing.

This sprint I also shipped a working API and a web page: paste a draft, get a verdict and source for every sentence.

Next: real earnings articles, press-release (8-K) sources, and testing it against prompt-injection attacks.

#DataScience #FinTech #Compliance #LLM #RAG #AIAgents
