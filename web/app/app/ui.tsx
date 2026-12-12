import type { ReactNode } from "react";
import { neiReason } from "./reasons";

// Shared look and result cards for the signed-in app. Same paper-and-ink palette as the
// landing page. No hooks here: used by client components and server pages alike.
export const card = "rounded-sm border border-rule bg-white";
export const input =
  "rounded-sm border border-rule bg-white px-3 py-2 text-sm text-ink placeholder:text-ink/40 focus:outline-2 focus:outline-ink";
export const primary =
  "rounded-sm bg-ink px-4 py-2 text-sm font-medium text-paper hover:bg-ink/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:opacity-50";
export const secondary =
  "rounded-sm border border-ink/30 px-4 py-2 text-sm font-medium hover:border-ink disabled:opacity-50";
export const danger =
  "rounded-sm border border-refuted px-4 py-2 text-sm font-medium text-refuted hover:bg-refuted hover:text-white disabled:opacity-50";

export function PageHead({ title, lead }: { title: string; lead: string }) {
  return (
    <div className="mb-8">
      <h1 className="font-serif text-3xl">{title}</h1>
      <p className="mt-2 max-w-2xl leading-relaxed text-ink/75">{lead}</p>
    </div>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="mt-4 rounded-sm border border-refuted bg-refuted/5 p-3 text-sm text-refuted">
      {children}
    </p>
  );
}

export type Label = "supported" | "refuted" | "not_enough_info" | "not_a_claim";
export type Citation = {
  kind: "xbrl" | "filing";
  accession: string;
  url?: string;
  concept?: string;
  value?: string;
  section?: string;
  text_span?: string;
  period?: { fiscal_year: number; fiscal_period: string; end: string };
};
export type ClaimResult = {
  id: string;
  text: string;
  label: Label;
  confidence: number;
  rationale: string;
  citations: Citation[];
  cost_usd: number;
  steps: number;
  tool_calls: number;
  error?: string | null;
};
// not_a_claim is missing from checks saved before it existed
export type Totals = { claims: number; supported: number; refuted: number; not_enough_info: number; not_a_claim?: number; cost_usd: number };
export type CheckResponse = { claims: ClaimResult[]; totals: Totals; skipped: number };

export type Source = {
  id: string;
  kind: "passage" | "xbrl";
  accession: string;
  section?: string | null;
  quote?: string | null;
  concept?: string | null;
  value?: string | null;
  unit?: string | null;
};
export type Filing = { form: string; accession: string; fiscal_year: number; fiscal_period: string; period_end: string; filed: string };
export type Answer = { answer: string; grounded: boolean; filing: Filing | null; sources: Source[]; cost_usd: number };

const BADGE: Record<Label | "pending" | "notfound", { text: string; cls: string }> = {
  supported: { text: "Supported", cls: "border-supported text-supported bg-supported/5" },
  refuted: { text: "Refuted", cls: "border-refuted text-refuted bg-refuted/5" },
  not_enough_info: { text: "Not enough info", cls: "border-review text-review bg-review/5" },
  not_a_claim: { text: "Not a claim", cls: "border-rule text-ink/50" },
  notfound: { text: "Not found in the filing", cls: "border-review text-review bg-review/5" },
  pending: { text: "Checking…", cls: "border-rule text-ink/60" },
};

export function Badge({ kind }: { kind: keyof typeof BADGE }) {
  return (
    <span className={`inline-block rounded-sm border px-2 py-0.5 text-xs font-medium ${BADGE[kind].cls}`}>
      {BADGE[kind].text}
    </span>
  );
}

// Only sec.gov links are rendered as links; everything else is plain text (PLAN.md section 9).
const secUrl = (u?: string) => {
  try {
    const h = new URL(u ?? "").hostname;
    return h === "sec.gov" || h.endsWith(".sec.gov") ? u : undefined;
  } catch {
    return undefined;
  }
};

function SourceLine({ children, accession, url }: { children: ReactNode; accession: string; url?: string }) {
  const link = secUrl(url);
  return (
    <div className="mt-2 rounded-sm border-l-2 border-rule bg-paper px-3 py-2 text-xs leading-relaxed">
      {children}
      <span className="text-ink/50">
        {" · "}
        {link ? (
          <a href={link} target="_blank" rel="noreferrer" className="underline underline-offset-2">
            {accession}
          </a>
        ) : (
          accession
        )}
      </span>
    </div>
  );
}

export function ClaimCard({ text, result: c }: { text: string; result?: ClaimResult }) {
  if (c?.label === "not_a_claim") {
    return (
      <li className="rounded-sm border border-dashed border-rule p-4 text-ink/50">
        <Badge kind="not_a_claim" />
        <p className="mt-2 text-sm">{text}</p>
        <p className="mt-1 text-xs">No factual statement to check against filings.</p>
      </li>
    );
  }
  return (
    <li className={`${card} p-4`}>
      <div className="flex items-center gap-2">
        <Badge kind={c ? c.label : "pending"} />
        {c && <span className="text-xs text-ink/50">confidence {(c.confidence * 100).toFixed(0)}%</span>}
        {c?.error && <span className="text-xs text-refuted">error: {c.error}</span>}
      </div>
      <p className="mt-2 text-sm">{text}</p>
      {c?.rationale && (
        <p className="mt-2 text-sm text-ink/70">
          {c.label === "not_enough_info" ? <>Why: {neiReason(c.rationale)}</> : c.rationale}
        </p>
      )}
      {c?.citations.map((ct, i) => (
        <SourceLine key={i} accession={ct.accession} url={ct.url}>
          {ct.kind === "xbrl" ? (
            <>
              XBRL {ct.concept} = {ct.value}
              {ct.period && ` (${ct.period.fiscal_period} ${ct.period.fiscal_year}, ends ${ct.period.end})`}
            </>
          ) : (
            <>
              {ct.section && `${ct.section}: `}“{ct.text_span}”
            </>
          )}
        </SourceLine>
      ))}
      {c && (
        <p className="mt-2 text-xs text-ink/40">
          {c.steps} steps · {c.tool_calls} tool calls · ${c.cost_usd.toFixed(4)}
        </p>
      )}
    </li>
  );
}

export function totalsLine(t: Totals) {
  const skipped = t.not_a_claim ? ` · ${t.not_a_claim} not a claim` : "";
  return `${t.claims} claims · ${t.supported} supported · ${t.refuted} refuted · ${t.not_enough_info} not enough info${skipped} · $${t.cost_usd.toFixed(4)}`;
}

export function AnswerCard({ ticker, result }: { ticker: string; result: Answer }) {
  const f = result.filing;
  return (
    <section className={`${card} p-5`} aria-live="polite">
      {f && (
        <p className="text-xs text-ink/50">
          {ticker.toUpperCase()} {f.form} · {f.fiscal_period} fiscal {f.fiscal_year} · period ended {f.period_end} · filed {f.filed}
        </p>
      )}
      {!result.grounded && (
        <div className="mt-2">
          <Badge kind="notfound" />
        </div>
      )}
      <p className="mt-3 leading-relaxed">{result.answer}</p>
      {result.sources.map((s, i) => (
        <SourceLine key={i} accession={s.accession}>
          {s.kind === "xbrl" ? (
            <>
              XBRL {s.concept} = {s.value} {s.unit}
            </>
          ) : (
            <>
              {s.section && `${s.section}: `}“{s.quote}”
            </>
          )}
        </SourceLine>
      ))}
      <p className="mt-3 text-xs text-ink/40">${result.cost_usd.toFixed(4)}</p>
    </section>
  );
}
