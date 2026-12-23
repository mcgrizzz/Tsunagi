#!/usr/bin/env bash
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
exec 9>"$HOME/.cache/tsunagi/tool-checks.lock"
flock -n 9 || { echo "$(date -Iseconds) another run of the tool checks is going" >&2; exit 1; }
export TSUNAGI_TOOL_CHECKS_LOCKED=1
git -C "$repo" fetch --quiet origin main
if [ -e "$work/.git" ]; then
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
exec tools/recheck_held.sh "$held"
