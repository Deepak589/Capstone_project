import Link from "next/link";
import { type ReactNode, Suspense } from "react";
import { apiGet } from "@/lib/api";
import Nav from "./Nav";
import SignOut from "./SignOut";

// Each page checks the session itself (apiGet redirects to /login), so the shell here
// stays static and only the email streams in.
export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col bg-paper text-ink md:flex-row">
      <aside className="border-b border-rule md:w-60 md:shrink-0 md:border-b-0 md:border-r">
        <div className="flex flex-col gap-6 px-4 py-5 md:sticky md:top-0 md:h-screen">
          <Link href="/" className="px-3 text-lg font-semibold">FilingCheck</Link>
          <Nav />
          <div className="mt-auto hidden border-t border-rule px-3 pt-4 text-sm md:block">
            <Suspense fallback={<p className="text-ink/40">…</p>}>
              <UserEmail />
            </Suspense>
            <div className="mt-2">
              <SignOut />
            </div>
          </div>
        </div>
      </aside>
      <main className="mx-auto w-full max-w-4xl flex-1 px-6 py-10">{children}</main>
    </div>
  );
}

async function UserEmail() {
  const user = await apiGet<{ email: string }>("/v1/auth/me");
  return <p className="truncate text-ink/60" title={user.email}>{user.email}</p>;
}
