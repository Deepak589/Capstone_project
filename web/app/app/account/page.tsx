import { apiGet } from "@/lib/api";
import { PageHead, card } from "../ui";
import { ChangePassword, DeleteAccount, SignOutEverywhere } from "./forms";

export const instant = false;

type Usage = { since: string; checks: number; questions: number; cost_usd: number };

export default async function AccountPage() {
  const [user, usage] = await Promise.all([
    apiGet<{ email: string }>("/v1/auth/me"),
    apiGet<Usage>("/v1/account/usage"),
  ]);
  const month = new Date(`${usage.since}T00:00:00Z`).toLocaleString("en-US", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
  const tiles: [string, string][] = [
    ["Checks", String(usage.checks)],
    ["Questions", String(usage.questions)],
    ["Model spend", `$${usage.cost_usd.toFixed(4)}`],
  ];
  return (
    <>
      <PageHead title="Account" lead={`Signed in as ${user.email}.`} />

      <section>
        <h2 className="text-sm font-semibold">Usage in {month}</h2>
        <dl className="mt-3 grid gap-3 sm:grid-cols-3">
          {tiles.map(([label, value]) => (
            <div key={label} className={`${card} p-4`}>
              <dt className="text-xs text-ink/60">{label}</dt>
              <dd className="mt-1 font-serif text-3xl">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-2 text-xs text-ink/50">Counted from your history. Deleted entries no longer count.</p>
      </section>

      <section className={`${card} mt-10 p-5`}>
        <h2 className="font-semibold">Change password</h2>
        <p className="mt-1 text-sm text-ink/70">Other devices are signed out. This one stays signed in.</p>
        <ChangePassword />
      </section>

      <section className={`${card} mt-6 p-5`}>
        <h2 className="font-semibold">Sign out everywhere</h2>
        <p className="mt-1 text-sm text-ink/70">Ends every session of this account, including this one.</p>
        <SignOutEverywhere />
      </section>

      <section className={`${card} mt-6 border-refuted/40 p-5`}>
        <h2 className="font-semibold text-refuted">Delete account</h2>
        <p className="mt-1 text-sm text-ink/70">
          Permanently deletes your account and your whole history. This cannot be undone.
        </p>
        <DeleteAccount email={user.email} />
      </section>
    </>
  );
}
