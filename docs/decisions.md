# Design decisions

One line per decision: date, decision, why.

- 2026-10-28: Ports and adapters architecture; domain depends only on Protocols in `domain/ports.py`. Keeps the core testable without live LLM/SEC calls and makes provider swaps a one-file change.
- 2026-10-28: Factories with a registry decorator (`LLMFactory`, `VerifierFactory`) in `bootstrap.py`. New providers and baselines are added without editing existing code; the eval runs all verifiers through one interface.
- 2026-10-28: `Verdict` model rejects Supported/Refuted without a citation. The "no evidence, no verdict" rule is enforced by the type, not by prompt wording.
- 2026-10-28: Pydantic frozen models for domain objects. Immutable values are safe to pass between agents and easy to compare in tests.
- 2026-10-28: Self-hosted Langfuse v2 in docker-compose (needs only Postgres). Langfuse Cloud's free tier is the fallback if local resources are tight.
- 2026-10-29: Metadata filtering: `cik` and `form` are hard filters never relaxed; fiscal year is a hard set (claim year + prior year) plus a soft boost for the exact year. A relaxation ladder loosens section, then years, then fiscal period when hits are too few, and logs the level used.
- 2026-10-29: Filter first, then exact vector search (B-tree on `cik, form, fiscal_year`) as the default. At ~50 companies a company filter keeps ~2% of chunks, so exact search is fast and has perfect recall; HNSW post-filtering would return too few rows. HNSW + `hnsw.iterative_scan` only for broad queries.
- 2026-10-29: Dense and sparse search get identical filters before RRF fusion, so fusion never mixes in unfiltered results.
- 2026-10-29: Test-driven development with three mandatory layers per feature (unit, integration, smoke), auto-marked by folder; live tests opt-in only. Coverage floor 85% enforced in CI.
- 2026-10-29: Domain error hierarchy; adapters translate SDK errors (e.g. Anthropic 429 -> `RateLimitedError`, 5xx -> retryable `LLMError`). Keeps dependency inversion intact and makes retry decisions explicit.
- 2026-10-29: Replaced class-level factory registries with `ProviderFactory` instances and a `Container`. Removes global mutable state that leaked between tests.
- 2026-10-29: SDK retries disabled (`max_retries=0`); retries will be a decorator applied only to `retryable` errors, so retry policy lives in one place.
- 2026-10-29: Security by architecture: verdicts are decided by code-checked evidence, not by the LLM, so a successful prompt injection can't produce a false Supported. Measured with a red-team set.
- 2026-10-31: SEC access is one `JsonFetcher` port with a decorator stack built in `bootstrap.build_sec_fetcher`: retry -> rate limit -> disk cache -> HTTP. Each behaviour is tested alone with a fake clock; the stack is integration-tested with a real disk cache.
- 2026-10-31: `SecHttpClient` only allows www.sec.gov and data.sec.gov (security: least privilege, no arbitrary URL fetch). 429/5xx/network errors are retryable; 404 and bad JSON are not.
- 2026-10-31: Disk cache writes atomically (temp file + rename) and never caches errors; corrupt entries are ignored and refetched.
