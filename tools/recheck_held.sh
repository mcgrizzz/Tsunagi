#!/usr/bin/env bash
# Hands the tools the local AI check held for a person (the JSON file
# tools/review_tool_changes.py --held writes) to Claude, headless: it runs
# /recheck-tool on them in its own worktree (dist/recheck) at the latest
# main, pushes a recheck-<tools> branch and opens a pull request for you to
# merge, a draft when it changes Tsunagi's own code. Each held commit is
# handed over once (~/.cache/tsunagi/tool-rechecks.txt): a tool held again at
# the same commit, its pull request still open, isn't. It may only use git, the
# PR and issue reads of gh, the repo's own scripts and its file tools, and never
# runs a tool's code. TSUNAGI_RECHECK=0 turns it off; TSUNAGI_RECHECK_MODEL
# (default opus) and TSUNAGI_RECHECK_BUDGET (dollars, default 20) set the run.
# It needs a lasting sign-in: `claude setup-token`, then CLAUDE_CODE_OAUTH_TOKEN
# in ~/.config/tsunagi/llm.env, which tools/tool_checks.sh reads.
set -euo pipefail
held="$1"
repo=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
[ "${TSUNAGI_RECHECK:-1}" = 0 ] && exit 0
handed="$HOME/.cache/tsunagi/tool-rechecks.txt"
touch "$handed"
# "name latest" for each held tool not handed over before.
new=$(python3 -c '
import json, sys
held = json.load(open(sys.argv[1]))["tools"]
done = set(open(sys.argv[2]).read().split("\n"))
print("\n".join(x for x in sorted(n + " " + t["latest"] for n, t in held.items()) if x not in done))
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
# The skills and instructions aren't in git; the checks find kiso beside the repo.
ln -sfn "$repo/.claude" "$agent/.claude"
ln -sfn "$repo/CLAUDE.md" "$agent/CLAUDE.md"
mkdir -p "$agent/dist" && cp "$held" "$agent/dist/held.json"   # dist/ is ignored
export KISO_SRC="$repo/../kiso/src"
claude=$(command -v claude || echo "$HOME/.local/bin/claude")   # a scheduled task's PATH may not have it
cd "$agent"
"$claude" -p "/recheck-tool $names

You're running unattended from tools/recheck_held.sh (the skill's Unattended section): the local AI check's report, its issue and these tools' commits are in dist/held.json." \
  --model "${TSUNAGI_RECHECK_MODEL:-opus}" --max-budget-usd "${TSUNAGI_RECHECK_BUDGET:-20}" \
  --permission-mode dontAsk \
  --allowedTools Read Edit Write Glob Grep \
    "Bash(git:*)" "Bash(gh issue view:*)" "Bash(gh pr create:*)" "Bash(gh pr list:*)" "Bash(gh pr view:*)" \
    "Bash(python3 tools/scan_client.py:*)" "Bash(python3 tools/compatible_clients.py:*)" \
    "Bash(python3 tools/check_clients.py:*)" "Bash(.claude/skills/verify/verify.sh:*)"
echo "$new" >>"$handed"
