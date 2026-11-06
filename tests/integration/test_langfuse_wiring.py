"""Real Langfuse SDK behind LangfuseTracer, with no reachable/authorised server: tracing must
never raise into a check."""

from langfuse import Langfuse

from filingcheck.adapters.tracing.langfuse import LangfuseTracer


def test_real_sdk_accepts_generations_and_events_without_raising() -> None:
    client = Langfuse(
        public_key="pk-lf-test",
        secret_key="sk-lf-test",
        host="http://localhost:1",
        max_retries=0,
        timeout=1,
    )
    tracer = LangfuseTracer(client)
    tracer.generation(
        "llm.complete",
        model="m",
        input=[{"role": "user", "content": "c"}],
        output="{}",
        input_tokens=1,
        output_tokens=1,
        latency_s=0.1,
        cached=False,
        error=None,
    )
    tracer.event("eval.done", n=1)
    client.shutdown()
