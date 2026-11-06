# FilingCheck

Pre-publication claim checking for financial content. Paste a draft; FilingCheck checks each factual claim against SEC filings and returns Supported, Refuted or Not Enough Info, with the source cited.

MSc Data Science capstone, Winter 2026/27.

## Setup

```bash
cp .env.example .env      # fill in SEC_USER_AGENT and ANTHROPIC_API_KEY
make install              # Python 3.11 venv + dev dependencies
make up                   # Postgres (pgvector) + Redis (LLM cache) + Langfuse
make test
```

## Layout

See `PLAN.md` for the architecture, design patterns and sprint plan, and `docs/decisions.md` for design decisions.
