import Link from "next/link";
import { apiGet } from "@/lib/api";
import { PageHead, card } from "../ui";
import { ClearHistory, DeleteEntry } from "./actions";
import { type HistoryItem, when } from "./types";

export const instant = false;

export default async function HistoryPage() {
  const items = await apiGet<HistoryItem[]>("/v1/history?limit=200");
  return (
    <>
      <PageHead
        title="History"
        lead="Your past checks and questions, newest first. Only you can see them. Delete any entry, or all of them."
      />
      {items.length === 0 ? (
        <div className={`${card} p-8 text-center text-ink/70`}>
          Nothing here yet. <Link href="/app" className="underline underline-offset-4">Check a draft</Link> or{" "}
          <Link href="/app/ask" className="underline underline-offset-4">ask a filing</Link>.
        </div>
      ) : (
        <>
          <ul className={`${card} divide-y divide-rule`}>
            {items.map((i) => (
              <li key={i.id} className="flex items-center gap-4 px-4 py-3">
                <span className="w-14 shrink-0 text-xs font-medium uppercase tracking-wide text-ink/50">
                  {i.kind === "check" ? "Check" : "Ask"}
                </span>
                <Link href={`/app/history/${i.id}`} className="min-w-0 flex-1 hover:underline">
                  <span className="block truncate text-sm">{i.title}</span>
                  <span className="block text-xs text-ink/50">
                    {when(i.created_at)} · {i.summary} · ${i.cost_usd.toFixed(4)}
                  </span>
                </Link>
                <DeleteEntry id={i.id} />
              </li>
            ))}
          </ul>
          <div className="mt-6">
            <ClearHistory count={items.length} />
          </div>
        </>
      )}
    </>
  );
}
