#!/usr/bin/env bash
# SessionEnd hook: summarize the transcript with Haiku, save for the next session.
set -u
out="${CLAUDE_PROJECT_DIR:-.}/.claude/session-summary.md"
tp=$(jq -r '.transcript_path // empty')
[ -f "$tp" ] || exit 0

convo=$(jq -r '
  select(.type=="user" or .type=="assistant")
  | .message.content as $c
  | (if ($c|type)=="string" then $c else ([$c[]? | select(.type=="text") | .text] | join("\n")) end) as $t
  | select($t != "" and ($t|startswith("<")|not))
  | "\(.type|ascii_upcase): \($t)"' "$tp" | tail -c 60000)
[ "${#convo}" -lt 500 ] && exit 0   # too short; keep the previous summary

# Run from a scratch dir with no tools: the project's hooks and CLAUDE.md never load,
# so no recursion, and the summarizer cannot touch repo files (an earlier version did).
cd "$(mktemp -d)" || exit 0
summary=$(claude -p --model claude-haiku-5-5 --tools "" --no-session-persistence --disable-slash-commands \
  "Summarize the Claude Code session transcript below for the next session to read. Sections: Goal, Done (files changed, decisions), Open / next steps, Gotchas. Under 300 words. Facts from the transcript only, no invention.

<transcript>
$convo
</transcript>") || exit 0
[ -n "$summary" ] || exit 0

{ echo "# Previous session summary ($(date '+%Y-%m-%d %H:%M'))"; echo; echo "$summary"; } > "$out"
