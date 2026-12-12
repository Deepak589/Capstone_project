"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ClaimCard, ErrorNote, PageHead, type ClaimResult, type Totals, input, primary, totalsLine } from "./ui";

// one row per claim; `result` arrives when that claim finishes (claims finish out of order)
type Row = { index: number; id: string; text: string; result?: ClaimResult };
type Event =
  | { type: "start"; skipped: number; claims: Row[] }
  | { type: "claim"; index: number; result: ClaimResult }
  | { type: "done"; skipped: number; totals: Totals };

const SAMPLE =
  "Apple reported net income of $93.7 billion in fiscal 2024. Microsoft's revenue was $245.1 billion in fiscal 2024.";

export default function Checker() {
  const [draft, setDraft] = useState(SAMPLE);
  const [rows, setRows] = useState<Row[]>([]);
  const [totals, setTotals] = useState<Totals | null>(null);
  const [skipped, setSkipped] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const router = useRouter();

  function apply(ev: Event) {
    if (ev.type === "start") {
      setRows(ev.claims);
      setSkipped(ev.skipped);
    } else if (ev.type === "claim") {
      setRows((rs) => rs.map((r) => (r.index === ev.index ? { ...r, result: ev.result } : r)));
    } else {
      setTotals(ev.totals);
    }
  }

  async function check() {
    setBusy(true);
    setError(null);
    setRows([]);
    setTotals(null);
    try {
      const res = await fetch("/api/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ draft }),
      });
      if (!res.ok || !res.body) {
        const body = await res.json().catch(() => null);
        if (res.status === 401) {
          router.push("/login"); // session expired or signed out elsewhere
          return;
        }
        if (res.status === 429) {
          throw new Error(`Rate limit reached. Try again in ${res.headers.get("retry-after") ?? "60"} seconds.`);
        }
        throw new Error(typeof body?.detail === "string" ? body.detail : `API returned ${res.status}`);
      }
      // NDJSON: one event per line
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      let finished = false;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += value;
        const lines = buf.split("\n");
        buf = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          const ev = JSON.parse(line) as Event;
          if (ev.type === "done") finished = true;
          apply(ev);
        }
      }
      if (!finished) throw new Error("The check stopped before every claim finished.");
      router.refresh(); // the check is now in History
    } catch (e) {
      setError(e instanceof Error ? e.message : "request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHead
        title="Check a draft"
        lead="Paste a draft. Each factual sentence is checked against SEC filings and gets a verdict with its source."
      />
      <textarea
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        maxLength={5000}
        rows={8}
        className={`${input} w-full leading-relaxed`}
        aria-label="Draft text"
      />
      <div className="mt-3 flex items-center gap-4">
        <button onClick={check} disabled={busy || !draft.trim()} className={primary}>
          {busy ? "Checking…" : "Check claims"}
        </button>
        <span className="text-xs text-ink/50">{draft.length}/5000 · up to 10 claims, a few seconds each</span>
      </div>

      {error && <ErrorNote>{error}</ErrorNote>}

      {rows.length > 0 && (
        <section className="mt-10">
          <p className="mb-4 text-sm font-medium" aria-live="polite">
            {totals ? totalsLine(totals) : `${rows.filter((r) => r.result).length} of ${rows.length} claims checked…`}
            {skipped > 0 && ` · ${skipped} not checked (limit)`}
          </p>
          <ul className="space-y-3">
            {rows.map((r) => (
              <ClaimCard key={r.id} text={r.text} result={r.result} />
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
