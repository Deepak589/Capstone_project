"""Domain error hierarchy. Adapters translate third-party exceptions into these,
so nothing above the adapter layer ever sees an SDK or HTTP exception."""

from __future__ import annotations


class FilingCheckError(Exception):
    """Base for all errors raised by FilingCheck code."""


class ConfigurationError(FilingCheckError):
    """Missing or invalid configuration. Not retryable."""


class BudgetExceededError(FilingCheckError):
    """An eval run hit its spend cap, or is projected to. Raise the cap on purpose."""


class ExternalServiceError(FilingCheckError):
    """A dependency (LLM, SEC, database) failed."""

    def __init__(self, message: str, *, service: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.service = service
        self.retryable = retryable


class LLMError(ExternalServiceError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message, service="llm", retryable=retryable)


class RateLimitedError(LLMError):
    def __init__(self, message: str = "rate limited") -> None:
        super().__init__(message, retryable=True)


class LLMOutputInvalidError(LLMError):
    """The model answered, but not in the requested schema."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=True)


class SourceUnavailableError(ExternalServiceError):
    """A data source (e.g. SEC EDGAR) could not be reached or returned an error."""


class ToolInputError(FilingCheckError):
    """An agent called a tool with arguments it may not use (unknown company, too wide a
    search, a filing after as_of). The message goes back to the agent so it can correct
    the call; nothing is searched."""


class EmailTakenError(FilingCheckError):
    """Sign-up with an email that already has an account."""
