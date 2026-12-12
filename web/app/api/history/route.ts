// DELETE /api/history: clear the signed-in user's history.
import { cookies } from "next/headers";
import { SESSION_COOKIE, forward } from "@/lib/api";

export async function DELETE() {
  return forward("/v1/history", "DELETE", (await cookies()).get(SESSION_COOKIE)?.value);
}
