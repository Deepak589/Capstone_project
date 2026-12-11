import { cookies } from "next/headers";
import Link from "next/link";
import { redirect } from "next/navigation";
import { API, SESSION_COOKIE, apiHeaders } from "@/lib/api";
import Checker from "./Checker";
import SignOut from "./SignOut";

// Blocks on the server: the session is checked before anything of the app is sent.
export const instant = false;

export default async function AppPage() {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) redirect("/login");
  const res = await fetch(`${API}/v1/auth/me`, { headers: apiHeaders(token), cache: "no-store" });
  if (res.status === 401) redirect("/login");
  if (!res.ok) throw new Error(`FilingCheck API returned ${res.status}`);
  const user: { email: string } = await res.json();
  return (
    <>
      <header className="border-b border-rule">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3 text-sm">
          <Link href="/" className="font-semibold">FilingCheck</Link>
          <span className="flex items-center gap-4">
            <span className="opacity-70">{user.email}</span>
            <SignOut />
          </span>
        </div>
      </header>
      <Checker />
    </>
  );
}
