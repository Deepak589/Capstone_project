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
