#!/usr/bin/env bash
# Hands the tools the local AI check held, and nothing covers yet, to Claude,
# then says where every changed tool is (tools/tool_outcomes.py) however this
# ends. Exits 1 when a tool failed.
# It needs a lasting sign-in: `claude setup-token`, then CLAUDE_CODE_OAUTH_TOKEN
# in ~/.config/tsunagi/llm.env, which tools/tool_checks.sh reads.
set -euo pipefail
held="$1"
here=$(cd "$(dirname "$0")/.." && pwd)
repo=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
if [ -z "${TSUNAGI_TOOL_CHECKS_LOCKED:-}" ]; then
  exec 9>"$HOME/.cache/tsunagi/tool-checks.lock"
  flock -n 9 || { echo "another run of the tool checks is going" >&2; exit 1; }
fi
agent="$repo/dist/recheck"   # a Python name: pytest imports the repo's __init__.py by its folder's name
status=0
ran=()
settle() {
  local code=$?
  python3 "$here/tools/tool_outcomes.py" settle "$held" ${ran[@]+"${ran[@]}"} --status "$status" || code=1
  exit "$code"
}
names=$(python3 "$here/tools/tool_outcomes.py" start "$held")
trap settle EXIT
if [ -z "$names" ]; then
  exit 0
fi
echo "== $(date -Iseconds) handing $names to Claude (/recheck-tool)"
git -C "$repo" fetch --quiet origin main
git -C "$repo" worktree remove --force "$agent" 2>/dev/null || true
git -C "$repo" worktree add --quiet --detach "$agent" origin/main
ln -sfn "$repo/.claude" "$agent/.claude"
ln -sfn "$repo/CLAUDE.md" "$agent/CLAUDE.md"
mkdir -p "$agent/dist" && cp "$held" "$agent/dist/held.json"
export KISO_SRC="$repo/../kiso/src"
claude=$(command -v claude || echo "$HOME/.local/bin/claude")   # a scheduled task's PATH may not have it
stamp=$(date +%Y%m%d-%H%M%S)
out="$HOME/.cache/tsunagi/tool-rechecks/$stamp.json"
mkdir -p "$(dirname "$out")"
cd "$agent"
commands=("git" "gh issue view" "tools/recheck_pr.sh" "gh pr list" "gh pr view" "python3 tools/scan_client.py"
          "python3 tools/compatible_clients.py" "python3 tools/check_clients.py" ".claude/skills/verify/verify.sh"
          "cat" "grep" "ls" "head" "tail" "wc" "mkdir")
allowed=(Read Edit Write Glob Grep)
for c in "${commands[@]}"; do allowed+=("Bash($c:*)"); done
listed=$(printf '`%s`, ' "${commands[@]}")
ran=(--run "$out" --left "$agent/dist/left.json")
"$claude" -p "/recheck-tool $names

You're running unattended from tools/recheck_held.sh (the skill's Unattended section): the local AI check's report, its issue and these tools' commits are in dist/held.json. The local model never got to a tool with \"sorted\": false there, so the report has no verdicts on it: read all of its changed pieces (python3 tools/check_clients.py NAME --packets dist/packets writes them; it exits 1 whenever a tool changed, which isn't an error).

Name your branch recheck-$stamp. Open the pull request with \`tools/recheck_pr.sh --title ... --body ...\` in place of \`gh pr create\`: it takes the same arguments, runs the project's check (formatting included) and the tested tools' tests on what you committed, pushes the branch and opens it. When the check fails it opens nothing: fix what it says, commit and run it again. A tool whose catalog entry needs a reference recorded can't be in the pull request, since that test fails until the owner records it: commit its work to the local branch recheck-$stamp-needs-reference, leave it out of the pull request's branch, and name that branch and the entries in dist/left.json. Don't commit website/data/tools-check.json: the site makes it. A pull request covers a tool only when it moves that tool's pin to the \"latest\" in dist/held.json. For every tool you leave out of it, write why to dist/left.json as {\"NAME\": \"one sentence, for the owner\"}: it's posted on the public issue, so no paths outside the repository.

Your shell commands must each start with one of: ${listed%, }. Run one command per call, without ; && | or \$( ): a chain is refused when any part of it isn't on the list. A refused command means use another way (the Read, Grep and Glob tools for files), not stop." \
  --model "${TSUNAGI_RECHECK_MODEL:-sonnet}" --max-budget-usd "${TSUNAGI_RECHECK_BUDGET:-5}" \
  --permission-mode dontAsk --allowedTools "${allowed[@]}" \
  --output-format json >"$out" || status=$?
python3 - "$out" <<'EOF' || cat "$out"
import json, sys
d = json.load(open(sys.argv[1]))
u = d.get("usage", {})
print(d.get("result") or "(no report)")
print(f"Claude ({', '.join(d.get('modelUsage', {})) or '?'}): {d.get('subtype')}, {d.get('num_turns')} turns, "
      f"{d.get('duration_ms', 0) / 60000:.0f} min; {u.get('input_tokens', 0) + u.get('cache_creation_input_tokens', 0):,} "
      f"tokens in, {u.get('cache_read_input_tokens', 0):,} cached, {u.get('output_tokens', 0):,} out; "
      f"${d.get('total_cost_usd', 0):.2f} at API prices")
EOF
