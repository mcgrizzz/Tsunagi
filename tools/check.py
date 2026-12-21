"""Check Python style, shared types, architecture, registrations and the shared client contract offline."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from tools import check_architecture, check_registration  # noqa: E402


def source_errors():
    for check in (check_architecture.problems, check_registration.problems):
        try:
            yield from check()
        except SyntaxError as exc:
            yield f"{exc.filename}:{exc.lineno}: {exc.msg}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="Format files after the other checks pass."
    )
    args = parser.parse_args()
    ruff = shutil.which("ruff")
    ty = shutil.which("ty")
    if not ruff or not ty:
        sys.exit("Activate the development environment with Ruff and ty. See docs/development.md.")
    if not (ROOT / "lib/shared").is_dir():
        sys.exit("Run `kiso vendor` to install the pinned web dependencies before checking types.")

    # Formatting can merge adjacent strings and hide a missing comma.
    lint = subprocess.run([ruff, "check", "--quiet", "."], cwd=ROOT, check=False)
    errors = list(source_errors())
    if errors:
        print(*errors, sep="\n", file=sys.stderr)
    if lint.returncode or errors:
        return 1

    types = subprocess.run(
        [ty, "check", "--python", sys.executable, "--error-on-warning"], cwd=ROOT, check=False
    )
    if types.returncode:
        return types.returncode

    command = [ruff, "format"]
    if not args.write:
        command.append("--check")
    formatting = subprocess.run([*command, "."], cwd=ROOT, check=False)
    if not formatting.returncode:
        print("Python style, shared types, architecture, registration and client contract passed.")
    return formatting.returncode


if __name__ == "__main__":
    raise SystemExit(main())
