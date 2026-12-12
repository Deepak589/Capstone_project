// Plain-language reasons for a Not enough info verdict, keyed by the code the API returns in
// `rationale`. Unknown codes and the agent's own words are shown as they are.
// tests/unit/api/test_reasons_map.py fails if a backend code is missing here.
export const NEI_REASONS: Record<string, string> = {
  // numeric path (check_numeric.NeiReason)
  extraction_failed: "Could not read the company, figure and period from this sentence.",
  extraction_rejected: "The company, figure or period read from this sentence did not match its wording.",
  unsupported_claim: "Percentages, ratios, negations and sentences with several figures are not checked automatically yet.",
  sub_company_scope: "The claim is about a segment, product or region, not the whole company.",
  causal_clause: "The claim gives a cause (“because…”, “driven by…”); causes are not checked automatically.",
  metric_unknown: "The figure is not one of the standard metrics checked (revenue, net income, operating income, EPS, assets, liabilities, cash, operating cash flow, R&D).",
  eps_basis_unstated: "EPS without “basic” or “diluted”: the filing reports both, so the claim is ambiguous.",
  period_unstated: "The claim does not say which fiscal year or quarter it covers.",
  calendar_period: "The claim uses a calendar period; filings report fiscal periods.",
  period_ambiguous: "The year could mean the fiscal or the calendar year for this company.",
  company_unresolved: "Could not tell which listed company the claim is about.",
  no_fact: "No filed figure was found for that period (it may not be filed yet).",
  no_change: "The figure was the same in both periods, so “up” or “down” cannot be confirmed.",
  ambiguous_precision: "The figure is rounded so that it could match the filed value or not.",
  // research agent guards (claim_agent)
  step_cap: "The filing search hit its step limit before finding evidence.",
  spend_cap: "The filing search hit its cost limit before finding evidence.",
  no_valid_citation: "The evidence found could not be matched word for word in the filing.",
  low_confidence: "Some evidence was found, but too weak to decide.",
  quote_check_failed: "The evidence check failed, so no verdict was given.",
  quote_does_not_back_label: "The quoted passage did not clearly confirm or contradict the claim.",
  agent_not_enough_info: "The filings searched do not say enough to confirm or contradict the claim.",
};

export const neiReason = (rationale: string) => NEI_REASONS[rationale] ?? rationale;
