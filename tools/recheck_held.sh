#!/usr/bin/env bash
# It needs a lasting sign-in: `claude setup-token`, then CLAUDE_CODE_OAUTH_TOKEN
# in ~/.config/tsunagi/llm.env, which tools/tool_checks.sh reads.
set -euo pipefail
held="$1"
repo=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
[ "${TSUNAGI_RECHECK:-1}" = 0 ] && exit 0
handed="$HOME/.cache/tsunagi/tool-rechecks.txt"
touch "$handed"
new=$(python3 -c '
import json, sys
held = json.load(open(sys.argv[1]))["tools"]
done = set(open(sys.argv[2]).read().split("\n"))
print("\n".join(x for x in sorted(n + " " + t["read"] for n, t in held.items()) if x not in done))
' "$held" "$handed")
if [ -z "$new" ]; then
  exit 0
fi
names=$(cut -d" " -f1 <<<"$new" | tr "\n" " " | sed "s/ $//")
echo "== $(date -Iseconds) handing $names to Claude (/recheck-tool)"
agent="$repo/dist/recheck"   # a Python name: pytest imports the repo's __init__.py by its folder's name
git -C "$repo" fetch --quiet origin main
git -C "$repo" worktree remove --force "$agent" 2>/dev/null || true
git -C "$repo" worktree add --quiet --detach "$agent" origin/main
ln -sfn "$repo/.claude" "$agent/.claude"
ln -sfn "$repo/CLAUDE.md" "$agent/CLAUDE.md"
mkdir -p "$agent/dist" && cp "$held" "$agent/dist/held.json"
export KISO_SRC="$repo/../kiso/src"
claude=$(command -v claude || echo "$HOME/.local/bin/claude")   # a scheduled task's PATH may not have it
out="$HOME/.cache/tsunagi/tool-rechecks/$(date +%Y%m%d-%H%M%S).json"
mkdir -p "$(dirname "$out")"
cd "$agent"
status=0
commands=("git" "gh issue view" "gh pr create" "gh pr list" "gh pr view" "python3 tools/scan_client.py"
          "python3 tools/compatible_clients.py" "python3 tools/check_clients.py" ".claude/skills/verify/verify.sh"
          "cat" "grep" "ls" "head" "tail" "wc" "mkdir")
allowed=(Read Edit Write Glob Grep)
for c in "${commands[@]}"; do allowed+=("Bash($c:*)"); done
listed=$(printf '`%s`, ' "${commands[@]}")
"$claude" -p "/recheck-tool $names

You're running unattended from tools/recheck_held.sh (the skill's Unattended section): the local AI check's report, its issue and these tools' commits are in dist/held.json. The local model never got to a tool with \"sorted\": false there, so the report has no verdicts on it: read all of its changed pieces (python3 tools/check_clients.py NAME --packets dist/packets writes them).

Your shell commands must each start with one of: ${listed%, }. Run one command per call, without ; && | or \$( ): a chain is refused when any part of it isn't on the list. A refused command means use another way (the Read, Grep and Glob tools for files), not stop." \
  --model "${TSUNAGI_RECHECK_MODEL:-sonnet}" --max-budget-usd "${TSUNAGI_RECHECK_BUDGET:-5}" \
  --permission-mode dontAsk --allowedTools "${allowed[@]}" \
  --output-format json >"$out" || status=$?
if python3 - "$out" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
u = d.get("usage", {})
print(d.get("result") or "(no report)")
print(f"Claude ({', '.join(d.get('modelUsage', {})) or '?'}): {d.get('subtype')}, {d.get('num_turns')} turns, "
      f"{d.get('duration_ms', 0) / 60000:.0f} min; {u.get('input_tokens', 0) + u.get('cache_creation_input_tokens', 0):,} "
      f"tokens in, {u.get('cache_read_input_tokens', 0):,} cached, {u.get('output_tokens', 0):,} out; "
      f"${d.get('total_cost_usd', 0):.2f} at API prices")
EOF
then
  echo "$new" >>"$handed"
else
  cat "$out"
fi
exit "$status"
