"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

type Mode = "login" | "signup";

const COPY: Record<Mode, { title: string; button: string; busy: string; switchText: string; switchHref: string; switchLink: string }> = {
  login: {
    title: "Sign in to FilingCheck",
    button: "Sign in",
    busy: "Signing in…",
    switchText: "No account yet?",
    switchHref: "/signup",
    switchLink: "Create one",
  },
  signup: {
    title: "Create your FilingCheck account",
    button: "Create account",
    busy: "Creating account…",
    switchText: "Already have an account?",
    switchHref: "/login",
    switchLink: "Sign in",
  },
};

export default function AuthForm({ mode }: { mode: Mode }) {
  const c = COPY[mode];
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const form = new FormData(e.currentTarget);
    try {
      const res = await fetch(`/api/auth/${mode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      if (res.ok) {
        router.push("/app");
        return;
      }
      const body = await res.json().catch(() => null);
      if (res.status === 422) {
        setError(
          mode === "signup"
            ? "Enter a valid email and a password of 8 to 128 characters."
            : "Invalid email or password.",
        );
      } else if (res.status === 429) {
        setError(`Too many attempts. Try again in ${res.headers.get("retry-after") ?? "60"} seconds.`);
      } else {
        setError(typeof body?.detail === "string" ? body.detail : `Sign-in failed (${res.status}).`);
      }
    } catch {
      setError("Could not reach FilingCheck. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex flex-1 items-center justify-center bg-paper px-4 py-16 text-ink">
      <form onSubmit={submit} className="w-full max-w-sm">
        <Link href="/" className="text-sm font-semibold text-ink">FilingCheck</Link>
        <h1 className="mt-6 font-serif text-3xl text-ink">{c.title}</h1>
        <label className="mt-8 block text-sm font-medium" htmlFor="email">Work email</label>
        <input
          id="email" name="email" type="email" required autoComplete="email" maxLength={254}
          className="mt-1 w-full rounded-sm border border-rule bg-white px-3 py-2 text-ink focus:outline-2 focus:outline-ink"
        />
        <label className="mt-4 block text-sm font-medium" htmlFor="password">Password</label>
        <input
          id="password" name="password" type="password" required minLength={8} maxLength={128}
          autoComplete={mode === "signup" ? "new-password" : "current-password"}
          className="mt-1 w-full rounded-sm border border-rule bg-white px-3 py-2 text-ink focus:outline-2 focus:outline-ink"
        />
        {mode === "signup" && <p className="mt-1 text-xs opacity-70">At least 8 characters.</p>}
        {error && (
          <p role="alert" className="mt-4 text-sm text-refuted">{error}</p>
        )}
        <button
          type="submit" disabled={busy}
          className="mt-6 w-full rounded-sm bg-ink px-4 py-2.5 text-sm font-medium text-paper hover:bg-ink/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:opacity-60"
        >
          {busy ? c.busy : c.button}
        </button>
        <p className="mt-6 text-sm">
          {c.switchText}{" "}
          <Link href={c.switchHref} className="underline underline-offset-4">{c.switchLink}</Link>
        </p>
      </form>
    </main>
  );
}
