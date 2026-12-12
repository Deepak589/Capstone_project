import { apiGet } from "@/lib/api";
import Ask from "../Ask";

// Blocks on the server: the session is checked before anything of the page is sent.
export const instant = false;

export default async function AskPage() {
  await apiGet("/v1/auth/me");
  return <Ask />;
}
