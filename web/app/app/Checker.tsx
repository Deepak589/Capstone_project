"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

type Label = "supported" | "refuted" | "not_enough_info";
type Citation = {
  kind: "xbrl" | "filing";
  accession: string;
  url?: string;
  concept?: string;
  value?: string;
  section?: string;
  text_span?: string;
  period?: { fiscal_year: number; fiscal_period: string; end: string };
};
type ClaimResult = {
  id: string;
  text: string;
  label: Label;
  confidence: number;
  rationale: string;
  citations: Citation[];
  cost_usd: number;
  steps: number;
  tool_calls: number;
  error?: string;
};
type Totals = { claims: number; supported: number; refuted: number; not_enough_info: number; cost_usd: number };
// one row per claim; `result` arrives when that claim finishes (claims finish out of order)
type Row = { index: number; id: string; text: string; result?: ClaimResult };
type Event =
  | { type: "start"; skipped: number; claims: Row[] }
  | { type: "claim"; index: number; result: ClaimResult }
  | { type: "done"; skipped: number; totals: Totals };

const BADGE: Record<Label, { text: string; cls: string }> = {
  supported: { text: "Supported", cls: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-100" },
  refuted: { text: "Refuted", cls: "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-100" },
  not_enough_info: { text: "Not enough info", cls: "bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-100" },
};

const SAMPLE =
  "Apple reported net income of $93.7 billion in fiscal 2024. Microsoft's revenue was $245.1 billion in fiscal 2024.";

// Only sec.gov links are rendered as links; everything else is plain text (PLAN.md section 9).
const secUrl = (u?: string) => {
  try {
    const h = new URL(u ?? "").hostname;
    return h === "sec.gov" || h.endsWith(".sec.gov") ? u : undefined;
  } catch {
    return undefined;
  }
};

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
    } catch (e) {
      setError(e instanceof Error ? e.message : "request failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-10">
      <h1 className="text-2xl font-semibold">Check a draft</h1>
      <p className="mb-6 text-sm opacity-70">
        Paste a draft. Each sentence is checked against SEC filings and gets a verdict with its source.
      </p>
      <textarea
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        maxLength={5000}
        rows={7}
        className="w-full rounded border border-neutral-400 bg-transparent p-3 text-sm"
        aria-label="Draft text"
      />
      <div className="mt-3 flex items-center gap-3">
        <button
          onClick={check}
          disabled={busy || !draft.trim()}
          className="rounded bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50"
        >
          {busy ? "Checking…" : "Check claims"}
        </button>
        <span className="text-xs opacity-60">{draft.length}/5000 · up to 10 claims, each takes a few seconds</span>
      </div>

      {error && (
        <p role="alert" className="mt-4 rounded border border-red-500 p-3 text-sm text-red-700 dark:text-red-300">
          {error}
        </p>
      )}

      {rows.length > 0 && (
        <section className="mt-8">
          <p className="mb-4 text-sm" aria-live="polite">
            {totals
              ? `${totals.claims} claims · ${totals.supported} supported · ${totals.refuted} refuted · ${totals.not_enough_info} not enough info · $${totals.cost_usd.toFixed(4)}`
              : `${rows.filter((r) => r.result).length} of ${rows.length} claims checked…`}
            {skipped > 0 && ` · ${skipped} not checked (limit)`}
          </p>
          <ul className="space-y-3">
            {rows.map(({ id, text, result: c }) => (
              <li key={id} className="rounded border border-neutral-400 p-4">
                {!c ? (
                  <>
                    <span className="rounded bg-neutral-200 px-2 py-0.5 text-xs dark:bg-neutral-800">Checking…</span>
                    <p className="mt-2 text-sm">{text}</p>
                  </>
                ) : (
                  <>
                    <div className="flex items-center gap-2">
                      <span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE[c.label].cls}`}>
                        {BADGE[c.label].text}
                      </span>
                      <span className="text-xs opacity-60">confidence {(c.confidence * 100).toFixed(0)}%</span>
                      {c.error && <span className="text-xs text-red-600">error: {c.error}</span>}
                    </div>
                    <p className="mt-2 text-sm">{c.text}</p>
                    {c.rationale && <p className="mt-2 text-sm opacity-80">{c.rationale}</p>}
                    {c.citations.map((ct, i) => (
                      <div key={i} className="mt-2 rounded bg-neutral-100 p-2 text-xs dark:bg-neutral-900">
                        {ct.kind === "xbrl" ? (
                          <span>
                            XBRL {ct.concept} = {ct.value}
                            {ct.period && ` (${ct.period.fiscal_period} ${ct.period.fiscal_year}, ends ${ct.period.end})`}
                          </span>
                        ) : (
                          <span>
                            {ct.section && `${ct.section}: `}“{ct.text_span}”
                          </span>
                        )}
                        {" · "}
                        {secUrl(ct.url) ? (
                          <a href={secUrl(ct.url)} target="_blank" rel="noreferrer" className="underline">
                            {ct.accession}
                          </a>
                        ) : (
                          ct.accession
                        )}
                      </div>
                    ))}
                    <p className="mt-2 text-xs opacity-50">
                      {c.steps} steps · {c.tool_calls} tool calls · ${c.cost_usd.toFixed(4)}
                    </p>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
