#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export QT_QPA_PLATFORM=offscreen
python -m pytest -q tests/test_permission_dialog_lifecycle.py
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
# Python on Windows ends each line with \r\n.
checks=$(python tools/check_registration.py --list-qt | tr -d '\r')
while IFS= read -r check; do
  echo "::group::$check"
  timeout 300 python "tools/$check.py" </dev/null
  echo "::endgroup::"
done <<< "$checks"
