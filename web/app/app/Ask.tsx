"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { AnswerCard, ErrorNote, PageHead, type Answer, input, primary } from "./ui";

export default function Ask() {
  const [ticker, setTicker] = useState("AAPL");
  const [question, setQuestion] = useState("What drove net sales in the latest quarter?");
  const [result, setResult] = useState<{ ticker: string; answer: Answer } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const router = useRouter();
  const ready = !busy && ticker.trim() !== "" && question.trim() !== "";

  async function ask() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ticker, question }),
      });
      const body = await res.json().catch(() => null);
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (res.status === 429) {
        throw new Error(`Rate limit reached. Try again in ${res.headers.get("retry-after") ?? "60"} seconds.`);
      }
      if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `API returned ${res.status}`);
      setResult({ ticker, answer: body as Answer });
      router.refresh(); // the question is now in History
    } catch (e) {
      setError(e instanceof Error ? e.message : "request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHead
        title="Ask a filing"
        lead="Ask a question about a company. The answer comes only from its latest stored 10-K or 10-Q, with the passages it used."
      />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) ask();
        }}
        className="flex flex-wrap gap-3"
      >
        <input
          value={ticker}
          onChange={(e) => setTicker(e.target.value.toUpperCase())}
          maxLength={10}
          className={`${input} w-28`}
          aria-label="Ticker"
          placeholder="Ticker"
        />
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={500}
          className={`${input} min-w-64 flex-1`}
          aria-label="Question"
          placeholder="Your question"
        />
        <button type="submit" disabled={!ready} className={primary}>
          {busy ? "Asking…" : "Ask"}
        </button>
      </form>

      {error && <ErrorNote>{error}</ErrorNote>}
      {result && (
        <div className="mt-8">
          <AnswerCard ticker={result.ticker} result={result.answer} />
        </div>
      )}
    </>
  );
}
