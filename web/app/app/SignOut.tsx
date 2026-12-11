"use client";

import { useRouter } from "next/navigation";

export default function SignOut() {
  const router = useRouter();
  async function signOut() {
    await fetch("/api/auth/logout", { method: "POST" });
    router.push("/");
    router.refresh();
  }
  return (
    <button onClick={signOut} className="underline underline-offset-4 ">
      Sign out
    </button>
  );
}
