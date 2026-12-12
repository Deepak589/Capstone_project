// DELETE /api/history/<id>: delete one entry of the signed-in user's history.
import { cookies } from "next/headers";
import { SESSION_COOKIE, forward } from "@/lib/api";

export async function DELETE(_: Request, ctx: RouteContext<"/api/history/[id]">) {
  const { id } = await ctx.params;
  if (!/^\d+$/.test(id)) return Response.json({ detail: "not found" }, { status: 404 });
  return forward(`/v1/history/${id}`, "DELETE", (await cookies()).get(SESSION_COOKIE)?.value);
}
