// Server-only helpers for talking to the FilingCheck API. The API key and the session
// token never reach browser JavaScript: the token lives in an httpOnly cookie.
export const API = process.env.FILINGCHECK_API_URL ?? "http://localhost:8000";
export const SESSION_COOKIE = "fc_session";

export function apiHeaders(token?: string): Record<string, string> {
  const key = process.env.FILINGCHECK_API_KEY;
  if (!key) throw new Error("FILINGCHECK_API_KEY is not set on the web server");
  const h: Record<string, string> = { "Content-Type": "application/json", "X-API-Key": key };
  if (token) h.Authorization = `Bearer ${token}`;
  return h;
}

// Server pages: GET an API path with the user's session. Signed out or expired -> /login;
// API 404 -> this page's 404.
export async function apiGet<T>(path: string): Promise<T> {
  const { cookies } = await import("next/headers");
  const { notFound, redirect } = await import("next/navigation");
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) redirect("/login");
  const res = await fetch(`${API}${path}`, { headers: apiHeaders(token), cache: "no-store" });
  if (res.status === 401) redirect("/login");
  if (res.status === 404) notFound(); // e.g. a deleted history entry, or someone else's
  if (!res.ok) throw new Error(`FilingCheck API returned ${res.status} for ${path}`);
  return res.json() as Promise<T>;
}

// Route handlers: forward one call to the API with the user's session and pass the answer back.
export async function forward(path: string, method: string, token?: string, body?: string): Promise<Response> {
  if (!token) return Response.json({ detail: "login required" }, { status: 401 });
  let upstream: Response;
  try {
    upstream = await fetch(`${API}${path}`, { method, headers: apiHeaders(token), body });
  } catch {
    return Response.json({ detail: "FilingCheck API is unreachable" }, { status: 502 });
  }
  const headers: Record<string, string> = {
    "Content-Type": upstream.headers.get("content-type") ?? "application/json",
  };
  const retry = upstream.headers.get("retry-after");
  if (retry) headers["Retry-After"] = retry;
  return new Response(upstream.status === 204 ? null : upstream.body, { status: upstream.status, headers });
}
