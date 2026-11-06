#!/usr/bin/env bash
# SessionStart hook: inject the saved summary as context.
f="${CLAUDE_PROJECT_DIR:-.}/.claude/session-summary.md"
[ -f "$f" ] && jq -Rs '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:.}}' "$f"
exit 0
