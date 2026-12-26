#!/usr/bin/env bash
# The unattended recheck's way to open its pull request (tools/recheck_held.sh):
# only once the project's check and the tested tools' tests pass on what's
# committed. Arguments go to `gh pr create`.
set -euo pipefail
cd "$(dirname "$0")/.."
branch=$(git branch --show-current)
case "$branch" in
  recheck-*) ;;
  *) echo "Work on a recheck-... branch, not ${branch:-a detached HEAD}." >&2; exit 1 ;;
esac
if ! git diff --quiet HEAD; then
  echo "Commit these first, so the check reads what's pushed:" >&2
  git diff --name-only HEAD >&2
  exit 1
fi
PATH="${TSUNAGI_VENVS:-$HOME/.venvs/tsunagi}/anki2611/bin:$HOME/.local/bin:$PATH"
if [ ! -d lib/shared ]; then
  PYTHONPATH="${KISO_SRC:?}" python -c "import sys; sys.argv = ['kiso', 'vendor']; from kiso_dev.cli import main; main()"
fi
if ! python tools/check.py ||
  ! PYTHONPATH="${KISO_SRC:?}" python -m pytest -q -p no:cacheprovider tests/test_clients.py tests/test_check_clients.py; then
  echo "No pull request yet: fix the above, commit and run this again." >&2
  exit 1
fi
git push --quiet --set-upstream origin "$branch"
url=$(gh pr list --head "$branch" --state open --json url --jq '.[0].url // empty')
if [ -n "$url" ]; then
  echo "Pushed to the pull request already open: $url"
  exit 0
fi
gh pr create --base main --head "$branch" "$@"
