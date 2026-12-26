#!/usr/bin/env bash
# Hands the tools the local AI check held, and nothing covers yet, to Claude
# (tools/recheck.py), then says where every changed tool is
# (tools/tool_outcomes.py) however this ends. Exits 1 when a tool failed.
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
tree="$repo/dist/recheck"   # a Python name: pytest imports the repo's __init__.py by its folder's name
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
echo "== $(date -Iseconds) handing $names to Claude"
git -C "$repo" fetch --quiet origin main
git -C "$repo" worktree remove --force "$tree" 2>/dev/null || true
git -C "$repo" worktree add --quiet --detach "$tree" origin/main
export KISO_SRC="${KISO_SRC:-$repo/../kiso/src}"
export PATH="$PATH:$HOME/.local/bin"   # a scheduled task's may not have it
(cd "$tree" && PYTHONPATH="$KISO_SRC" "${TSUNAGI_VENVS:-$HOME/.venvs/tsunagi}/anki2611/bin/python" -c \
  "import sys; sys.argv = ['kiso', 'vendor']; from kiso_dev.cli import main; main()")
out="$HOME/.cache/tsunagi/tool-rechecks/$(date +%Y%m%d-%H%M%S).json"
mkdir -p "$(dirname "$out")"
ran=(--run "$out" --left "${out%.json}.left")
# shellcheck disable=SC2086  # names are folder names, split on purpose
python3 "$here/tools/recheck.py" "$held" "$out" "${out%.json}.left" $names || status=$?
python3 - "$out" <<'EOF' || true
import json, sys
d = json.load(open(sys.argv[1]))
u = d.get("usage", {})
if u:
    print(f"Claude ({', '.join(d.get('modelUsage', {})) or '?'}): {d.get('subtype')}, {d.get('num_turns')} turns, "
          f"{d.get('duration_ms', 0) / 60000:.0f} min; {u.get('input_tokens', 0) + u.get('cache_creation_input_tokens', 0):,} "
          f"tokens in, {u.get('cache_read_input_tokens', 0):,} cached, {u.get('output_tokens', 0):,} out; "
          f"${d.get('total_cost_usd', 0):.2f} at API prices, last round")
EOF
