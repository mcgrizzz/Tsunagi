"""Build or check every shared client case suite without starting Anki or a client."""

import argparse
import json
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from packages.spec.cases import contract  # noqa: E402


def load_cases(path: Path) -> list:
    cases = runpy.run_path(str(path)).get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"{path.name}: expected a nonempty cases list")
    names = set()
    for case in cases:
        name = case.get("name") if isinstance(case, dict) else None
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError(f"{path.name}: invalid or duplicate case name {name!r}")
        names.add(name)
    return cases


def discover(source: Path = HERE) -> dict[str, list]:
    paths = sorted(p for p in source.glob("*.py") if p.name != "build.py")
    if not paths:
        raise ValueError("no client case suites found")
    return {p.stem: load_cases(p) for p in paths}


def suites() -> dict[str, str]:
    suites = discover()
    names = json.loads((ROOT / "packages/spec/names.json").read_text(encoding="utf-8"))
    api = json.loads((ROOT / "tests/snapshots/openapi.json").read_text(encoding="utf-8"))
    contract.validate(suites, names, api)
    outputs = {}
    for name, cases in suites.items():
        lines = ",\n".join(json.dumps(c, ensure_ascii=False, allow_nan=False) for c in cases)
        outputs[name] = f'{{"cases": [\n{lines}\n]}}\n'
    return outputs


def check_files(outputs, folder=HERE.parent):
    expected = {f"{name}.json": text for name, text in outputs.items()}
    actual = {path.name: path.read_text(encoding="utf-8") for path in folder.glob("*.json")}
    stale = [
        name
        for name in sorted(expected.keys() | actual.keys())
        if expected.get(name) != actual.get(name)
    ]
    if stale:
        raise ValueError(
            f"Missing, stale or obsolete: {', '.join(stale)}. Remove obsolete JSON and run npm run cases."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Compare generated files without writing."
    )
    args = parser.parse_args()
    try:
        output = suites()
        if args.check:
            check_files(output)
        else:
            for name, contents in output.items():
                (HERE.parent / f"{name}.json").write_text(contents, encoding="utf-8")
    except ValueError as exc:
        sys.exit(str(exc))
