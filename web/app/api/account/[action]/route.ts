// POST /api/account/password | delete | logout-all. Deleting the account or signing out
// everywhere also clears this browser's session cookie.
import { cookies } from "next/headers";
import { SESSION_COOKIE, forward } from "@/lib/api";

const PATHS: Record<string, string> = {
  password: "/v1/account/password",
  delete: "/v1/account/delete",
  "logout-all": "/v1/auth/logout-all",
};

export async function POST(request: Request, ctx: RouteContext<"/api/account/[action]">) {
  const { action } = await ctx.params;
  const path = PATHS[action];
  if (!path) return Response.json({ detail: "not found" }, { status: 404 });
  const jar = await cookies();
  const body = action === "logout-all" ? undefined : await request.text();
  const res = await forward(path, "POST", jar.get(SESSION_COOKIE)?.value, body);
  if (res.ok && action !== "password") jar.delete(SESSION_COOKIE);
  return res;
}
