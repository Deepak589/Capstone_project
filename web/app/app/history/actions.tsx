"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { danger } from "../ui";

async function remove(path: string): Promise<boolean> {
  const res = await fetch(path, { method: "DELETE" });
  return res.ok;
}

export function DeleteEntry({ id, back = false }: { id: number; back?: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return (
    <button
      disabled={busy}
      onClick={async () => {
        if (!confirm("Delete this entry from your history?")) return;
        setBusy(true);
        if (await remove(`/api/history/${id}`)) {
          if (back) router.push("/app/history");
          router.refresh();
        } else setBusy(false);
      }}
      className="shrink-0 text-xs text-ink/50 underline-offset-2 hover:text-refuted hover:underline disabled:opacity-50"
    >
      Delete
    </button>
  );
}

export function ClearHistory({ count }: { count: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return (
    <button
      disabled={busy}
      onClick={async () => {
        if (!confirm(`Delete all ${count} entries? This cannot be undone.`)) return;
        setBusy(true);
        await remove("/api/history");
        router.refresh();
        setBusy(false);
      }}
      className={danger}
    >
      Clear all history
    </button>
  );
}
