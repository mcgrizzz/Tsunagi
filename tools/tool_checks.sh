#!/usr/bin/env bash
# The local AI check of the tested tools (tools/review_tool_changes.py), for a
# scheduled task: in its own worktree (dist/tool-checks) on the latest main,
# on the tools-recheck branch, so the checkout you work in is never touched;
# the pins it moves go to that branch's pull request, for you to merge, and
# the tools it holds to tools/recheck_held.sh (Claude, its own pull request).
# Each run starts that branch again from main: the pins it moved last time
# are moved again if they're still unmerged. Reads the model's settings from
# ~/.config/tsunagi/llm.env (docs/development.md), uses gh's login for GitHub,
# and adds its output to ~/.cache/tsunagi/tool-checks.log. Arguments go to the
# script.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
work="$repo/dist/tool-checks"
config="${TSUNAGI_LLM_ENV:-$HOME/.config/tsunagi/llm.env}"
if [ -f "$config" ]; then set -a; . "$config"; set +a; fi
# Each tool's commit lookups and stars, past GitHub's 60 requests an hour.
GH_TOKEN="${GH_TOKEN:-$(gh auth token)}"
export GH_TOKEN
log="$HOME/.cache/tsunagi/tool-checks.log"
mkdir -p "$(dirname "$log")"
exec > >(tee -a "$log") 2>&1
git -C "$repo" fetch --quiet origin main
if [ -e "$work/.git" ]; then
  # Only its own commits are dropped; anything else on the branch stops it.
  other=$(git -C "$work" log --format=%s origin/main..HEAD | grep -v '^Tested tools (automatic): ' || true)
  if [ -n "$other" ]; then
    echo "tools-recheck has commits of its own; merge or move them first:" >&2
    echo "$other" >&2
    exit 1
  fi
  git -C "$work" reset --quiet --hard origin/main
else
  git -C "$repo" worktree add --quiet -B tools-recheck "$work" origin/main
fi
cd "$work"
echo "== $(date -Iseconds)"
held="$HOME/.cache/tsunagi/tool-checks-held.json"
python3 tools/review_tool_changes.py --commit --pr --post --held "$held" "$@"
# What it held for a person goes to Claude (/recheck-tool), which opens a pull request.
exec tools/recheck_held.sh "$held"
