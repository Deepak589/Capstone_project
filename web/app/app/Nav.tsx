"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  ["/app", "Check a draft"],
  ["/app/ask", "Ask a filing"],
  ["/app/history", "History"],
  ["/app/account", "Account"],
] as const;

export default function Nav() {
  const path = usePathname();
  return (
    <nav aria-label="App" className="flex gap-1 md:flex-col">
      {LINKS.map(([href, label]) => {
        const active = href === "/app" ? path === href : path.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`rounded-sm px-3 py-2 text-sm ${active ? "bg-ink font-medium text-paper" : "text-ink/75 hover:bg-white hover:text-ink"}`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
