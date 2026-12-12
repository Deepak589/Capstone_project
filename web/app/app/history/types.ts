export type HistoryItem = {
  id: number;
  kind: "check" | "ask";
  title: string;
  summary: string;
  cost_usd: number;
  created_at: string;
};

export const when = (iso: string) =>
  new Date(iso).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
