"""Check Python lint and formatting locally. Use --write to apply formatting."""

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Format files after lint passes.")
    args = parser.parse_args()

    # Formatting can merge adjacent strings and hide a missing comma from ISC001.
    lint = subprocess.run(["ruff", "check", "."], cwd=ROOT, check=False)
    if lint.returncode:
        return lint.returncode

    command = ["ruff", "format"]
    if not args.write:
        command.append("--check")
    return subprocess.run([*command, "."], cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
