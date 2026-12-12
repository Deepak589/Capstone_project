import Link from "next/link";
import { notFound } from "next/navigation";
import { apiGet } from "@/lib/api";
import { type Answer, AnswerCard, type CheckResponse, ClaimCard, card, totalsLine } from "../../ui";
import { DeleteEntry } from "../actions";
import { type HistoryItem, when } from "../types";

export const instant = false;

type Entry = HistoryItem & { request: Record<string, string>; result: unknown };

export default async function EntryPage(props: PageProps<"/app/history/[id]">) {
  const { id } = await props.params;
  if (!/^\d+$/.test(id)) notFound();
  const entry = await apiGet<Entry>(`/v1/history/${id}`);

  return (
    <>
      <div className="mb-6 flex items-center justify-between text-sm">
        <Link href="/app/history" className="text-ink/60 hover:text-ink hover:underline">← History</Link>
        <DeleteEntry id={entry.id} back />
      </div>
      <p className="text-xs font-medium uppercase tracking-wide text-ink/50">
        {entry.kind === "check" ? "Check" : "Ask"} · {when(entry.created_at)}
      </p>
      {entry.kind === "check" ? (
        <CheckEntry draft={entry.request.draft} result={entry.result as CheckResponse} />
      ) : (
        <>
          <h1 className="mt-2 mb-6 font-serif text-2xl">{entry.request.question}</h1>
          <AnswerCard ticker={entry.request.ticker} result={entry.result as Answer} />
        </>
      )}
    </>
  );
}

function CheckEntry({ draft, result }: { draft: string; result: CheckResponse }) {
  return (
    <>
      <h1 className="mt-2 font-serif text-2xl">Checked draft</h1>
      <blockquote className={`${card} mt-4 whitespace-pre-wrap p-4 text-sm leading-relaxed`}>{draft}</blockquote>
      <p className="mt-8 mb-4 text-sm font-medium">
        {totalsLine(result.totals)}
        {result.skipped > 0 && ` · ${result.skipped} not checked (limit)`}
      </p>
      <ul className="space-y-3">
        {result.claims.map((c) => (
          <ClaimCard key={c.id} text={c.text} result={c} />
        ))}
      </ul>
    </>
  );
}
