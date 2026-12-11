import { cookies } from "next/headers";
import { API, SESSION_COOKIE, apiHeaders } from "@/lib/api";

const WEEK_S = 7 * 24 * 3600; // matches the API's session lifetime

// POST /api/auth/signup | login | logout. Sets or clears the session cookie.
export async function POST(request: Request, ctx: RouteContext<"/api/auth/[action]">) {
  const { action } = await ctx.params;
  if (!["signup", "login", "logout"].includes(action)) {
    return Response.json({ detail: "not found" }, { status: 404 });
  }
  const jar = await cookies();
  const token = jar.get(SESSION_COOKIE)?.value;
  let upstream: Response;
  try {
    upstream = await fetch(`${API}/v1/auth/${action}`, {
      method: "POST",
      headers: apiHeaders(action === "logout" ? token : undefined),
      body: action === "logout" ? undefined : await request.text(),
    });
  } catch {
    return Response.json({ detail: "FilingCheck API is unreachable" }, { status: 502 });
  }
  if (action === "logout") {
    jar.delete(SESSION_COOKIE); // signed out here even if the API session was already gone
    return new Response(null, { status: 204 });
  }
  const body = await upstream.json().catch(() => ({}));
  if (!upstream.ok) {
    const headers: Record<string, string> = {};
    const retry = upstream.headers.get("retry-after");
    if (retry) headers["Retry-After"] = retry;
    return Response.json(body, { status: upstream.status, headers });
  }
  jar.set(SESSION_COOKIE, body.token, {
    httpOnly: true,
    sameSite: "lax", // blocks cross-site POSTs carrying the cookie (CSRF)
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: WEEK_S,
  });
  return Response.json({ user: body.user }); // the token stays in the cookie only
}
