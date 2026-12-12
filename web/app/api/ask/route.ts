// Server-side proxy to the FastAPI filing Q&A. Adds the service API key and the user's
// login session from the httpOnly cookie, like /api/check.
import { cookies } from "next/headers";
import { API, SESSION_COOKIE, apiHeaders } from "@/lib/api";

export async function POST(request: Request) {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return Response.json({ detail: "login required" }, { status: 401 });
  let upstream: Response;
  try {
    upstream = await fetch(`${API}/v1/ask`, {
      method: "POST",
      headers: apiHeaders(token),
      body: await request.text(),
      signal: request.signal,
    });
  } catch {
    return Response.json({ detail: "FilingCheck API is unreachable" }, { status: 502 });
  }
  const headers: Record<string, string> = {
    "Content-Type": upstream.headers.get("content-type") ?? "application/json",
  };
  const retry = upstream.headers.get("retry-after");
  if (retry) headers["Retry-After"] = retry;
  return new Response(upstream.body, { status: upstream.status, headers });
}
