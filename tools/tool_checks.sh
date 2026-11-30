#!/usr/bin/env bash
# The local AI check of the tested tools (tools/review_tool_changes.py), for a
# scheduled task: in its own worktree (dist/tool-checks) on the latest main,
# on the tools-recheck branch, so the checkout you work in is never touched.
# Each run starts that branch again from main: the pins it moved last time
# are moved again if they're still unmerged. Reads the model's settings from
# ~/.config/tsunagi/llm.env (docs/development.md). Arguments go to the script.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
work="$repo/dist/tool-checks"
config="${TSUNAGI_LLM_ENV:-$HOME/.config/tsunagi/llm.env}"
if [ -f "$config" ]; then set -a; . "$config"; set +a; fi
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
exec python3 tools/review_tool_changes.py --commit --post "$@"
