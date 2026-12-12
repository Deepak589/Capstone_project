"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorNote, danger, input, primary, secondary } from "../ui";

async function post(action: string, body?: object): Promise<string | null> {
  const res = await fetch(`/api/account/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.ok) return null;
  if (res.status === 429) return `Too many attempts. Try again in ${res.headers.get("retry-after") ?? "60"} seconds.`;
  const detail = (await res.json().catch(() => null))?.detail;
  if (res.status === 403) return "That password is wrong.";
  if (res.status === 422) return "The new password needs at least 8 characters.";
  return typeof detail === "string" ? detail : `Request failed (${res.status}).`;
}

export function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="mt-4 grid max-w-sm gap-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const err = await post("password", { current_password: current, new_password: next });
        setMsg(err ? { ok: false, text: err } : { ok: true, text: "Password changed." });
        if (!err) {
          setCurrent("");
          setNext("");
        }
        setBusy(false);
      }}
    >
      <label className="text-sm font-medium" htmlFor="current">Current password</label>
      <input id="current" type="password" autoComplete="current-password" value={current}
        onChange={(e) => setCurrent(e.target.value)} className={input} required />
      <label className="text-sm font-medium" htmlFor="new">New password</label>
      <input id="new" type="password" autoComplete="new-password" minLength={8} maxLength={128} value={next}
        onChange={(e) => setNext(e.target.value)} className={input} required />
      <div>
        <button type="submit" disabled={busy} className={primary}>{busy ? "Saving…" : "Change password"}</button>
      </div>
      {msg && (msg.ok ? <p role="status" className="text-sm text-supported">{msg.text}</p> : <ErrorNote>{msg.text}</ErrorNote>)}
    </form>
  );
}

export function SignOutEverywhere() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  return (
    <button
      disabled={busy}
      className={`${secondary} mt-4`}
      onClick={async () => {
        if (!confirm("Sign out on every device, including this one?")) return;
        setBusy(true);
        await post("logout-all");
        router.push("/login");
        router.refresh();
      }}
    >
      Sign out everywhere
    </button>
  );
}

export function DeleteAccount({ email }: { email: string }) {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="mt-4 grid max-w-sm gap-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const err = await post("delete", { password });
        if (err) {
          setError(err);
          setBusy(false);
          return;
        }
        router.push("/");
        router.refresh();
      }}
    >
      <label className="text-sm font-medium" htmlFor="confirm-email">Type your email to confirm</label>
      <input id="confirm-email" value={typed} onChange={(e) => setTyped(e.target.value)} className={input}
        autoComplete="off" placeholder={email} />
      <label className="text-sm font-medium" htmlFor="delete-password">Password</label>
      <input id="delete-password" type="password" autoComplete="current-password" value={password}
        onChange={(e) => setPassword(e.target.value)} className={input} required />
      <div>
        <button type="submit" disabled={busy || typed.trim().toLowerCase() !== email} className={danger}>
          {busy ? "Deleting…" : "Delete my account"}
        </button>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </form>
  );
}
