import Link from "next/link";

// Real filed figures: Apple FY2024 net income $93.7B (10-K); Microsoft FY2024 revenue
// $245.1B vs $211.9B in FY2023 (10-K), i.e. +15.7%, so "grew 25%" is refuted.
type Verdict = "supported" | "refuted" | "review";
const DRAFT: { lead: string; claim: string; verdict: Verdict; note: string; source: string }[] = [
  {
    lead: "Apple reported net income of ",
    claim: "$93.7 billion in fiscal 2024.",
    verdict: "supported",
    note: "Supported",
    source: "Form 10-K, fiscal 2024. Net income $93,736 million.",
  },
  {
    lead: "Microsoft's revenue ",
    claim: "grew 25% in fiscal 2024.",
    verdict: "refuted",
    note: "Refuted",
    source: "Form 10-K: $211.9B in fiscal 2023, $245.1B in fiscal 2024. Growth calculated: 15.7%.",
  },
  {
    lead: "",
    claim: "Management expects margins to expand next year.",
    verdict: "review",
    note: "Not enough info",
    source: "Forward-looking. No filing can confirm it, so it goes to a reviewer.",
  },
];

const TONE: Record<Verdict, string> = {
  supported: "text-supported border-supported",
  refuted: "text-refuted border-refuted",
  review: "text-review border-review",
};

const STEPS = [
  ["Paste the draft", "An analyst note, a fund factsheet or an earnings article, up to 5,000 characters."],
  ["Each factual sentence becomes a claim", "Opinions and filler are left alone. Every claim keeps its company, metric and fiscal period."],
  ["Claims are checked against the filings", "Numbers come from the XBRL data in 10-K and 10-Q filings, and growth or margins are calculated in code, never by the language model. Statements in words are matched to filing passages."],
  ["You get a verdict with its source", "Each verdict cites the exact figure or passage. Anything uncertain is marked for a person to review."],
];

const VERDICTS: [string, string, string][] = [
  ["Supported", "text-supported", "The filing confirms the claim. The citation shows the figure or passage that does."],
  ["Refuted", "text-refuted", "The filing contradicts the claim. You see what was filed and what was calculated."],
  ["Not enough info", "text-review", "No source settles it. FilingCheck says so instead of guessing, and a reviewer decides."],
];

const USERS: [string, string][] = [
  ["Compliance reviewers", "Substantiate material statements of fact in adviser marketing under SEC Marketing Rule 206(4)-1."],
  ["Equity research analysts", "Confirm every figure in a note before it goes to clients."],
  ["Financial editors", "Check earnings coverage against what the company actually filed."],
  ["Investor relations teams", "Make sure the deck says what the 10-K says."],
];

export default function Landing() {
  return (
    <div className="flex-1 bg-paper text-ink">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <span className="text-lg font-semibold">FilingCheck</span>
        <nav className="flex items-center gap-5 text-sm">
          <Link href="/login" className="underline-offset-4 hover:underline">Sign in</Link>
          <Link href="/signup" className="rounded-sm bg-ink px-4 py-2 font-medium text-paper hover:bg-ink/90">
            Create account
          </Link>
        </nav>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl gap-12 px-6 pb-20 pt-12 lg:grid-cols-[5fr_7fr] lg:pt-20">
          <div>
            <h1 className="font-serif text-4xl leading-[1.1] sm:text-5xl">
              Check every claim in your draft against the company&apos;s filings.
            </h1>
            <p className="mt-6 max-w-md text-lg leading-relaxed opacity-80">
              FilingCheck reads a financial draft, finds each factual claim and checks it against SEC
              10-K and 10-Q filings. Every verdict comes with the figure or passage it rests on.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/signup" className="rounded-sm bg-ink px-5 py-3 font-medium text-paper hover:bg-ink/90">
                Create account
              </Link>
              <Link href="/login" className="rounded-sm border border-ink/30 px-5 py-3 font-medium hover:border-ink">
                Sign in
              </Link>
            </div>
          </div>

          <figure aria-label="Example: a draft paragraph with each claim checked" className="rounded-sm border border-rule bg-white shadow-[0_1px_0_#d6dde5]">
            <figcaption className="border-b border-rule px-6 py-3 text-sm opacity-70">
              Client letter, draft 3
            </figcaption>
            <ol className="divide-y divide-rule">
              {DRAFT.map((d, i) => (
                <li key={i} className="grid gap-3 px-6 py-5 md:grid-cols-[1fr_14rem] md:gap-6">
                  <p className="font-serif text-xl leading-relaxed">
                    {d.lead}
                    <mark
                      className="mark-in bg-gradient-to-r from-mark to-mark bg-no-repeat text-ink"
                      style={{ animationDelay: `${300 + i * 450}ms`, backgroundColor: "transparent" }}
                    >
                      {d.claim}
                    </mark>
                  </p>
                  <div className={`border-l-2 pl-3 text-sm ${TONE[d.verdict]}`}>
                    <p className="font-semibold">{d.note}</p>
                    <p className="mt-1 text-ink/75">{d.source}</p>
                  </div>
                </li>
              ))}
            </ol>
          </figure>
        </section>

        <section className="border-t border-rule bg-white">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <h2 className="font-serif text-3xl">How a check works</h2>
            <ol className="mt-10 grid gap-10 md:grid-cols-2 lg:grid-cols-4">
              {STEPS.map(([title, body], i) => (
                <li key={title}>
                  <span className="font-serif text-3xl text-ink/40">{i + 1}</span>
                  <h3 className="mt-2 font-semibold">{title}</h3>
                  <p className="mt-2 leading-relaxed opacity-80">{body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mx-auto grid max-w-6xl gap-12 px-6 py-20 lg:grid-cols-2">
          <div>
            <h2 className="font-serif text-3xl">Three verdicts, never a guess</h2>
            <p className="mt-4 max-w-md leading-relaxed opacity-80">
              Marking a wrong claim as Supported is the worst mistake a checker can make. FilingCheck is
              built to say Not enough info when the evidence is thin. Its design target is fewer than 5 in
              100 wrong claims marked Supported.
            </p>
          </div>
          <dl className="divide-y divide-rule border-y border-rule">
            {VERDICTS.map(([name, tone, body]) => (
              <div key={name} className="grid gap-1 py-5 sm:grid-cols-[10rem_1fr]">
                <dt className={`font-semibold ${tone}`}>{name}</dt>
                <dd className="leading-relaxed opacity-80">{body}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="border-t border-rule bg-white">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <h2 className="font-serif text-3xl">Who uses it</h2>
            <ul className="mt-10 grid gap-8 sm:grid-cols-2">
              {USERS.map(([who, why]) => (
                <li key={who} className="border-l-2 border-ink pl-4">
                  <h3 className="font-semibold">{who}</h3>
                  <p className="mt-1 max-w-md leading-relaxed opacity-80">{why}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 py-20">
          <h2 className="max-w-2xl font-serif text-3xl">Check your next draft before it goes out.</h2>
          <p className="mt-4 max-w-xl leading-relaxed opacity-80">
            Coverage today: about 40 large US companies, with 10-K and 10-Q filings from the last three
            fiscal years.
          </p>
          <Link href="/signup" className="mt-8 inline-block rounded-sm bg-ink px-5 py-3 font-medium text-paper hover:bg-ink/90">
            Create account
          </Link>
        </section>
      </main>

      <footer className="border-t border-rule">
        <p className="mx-auto max-w-6xl px-6 py-8 text-sm opacity-70">
          FilingCheck is an MSc Data Science capstone prototype. Its verdicts support a compliance review;
          they do not replace one.
        </p>
      </footer>
    </div>
  );
}
