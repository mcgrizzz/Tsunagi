"""Check explicit registrations from disk, without starting Anki, Qt or Node."""

import ast
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from packages.spec.cases.source import build  # noqa: E402

# These two real-Anki checks are run by hand (docs/development.md).
MANUAL_QT = {"check_media", "check_fsrs_helper_provider"}


def parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def handlers(directory: Path, root: Path):
    for path in sorted(directory.rglob("*.py")):
        if path.parent != directory:
            yield (
                path,
                f"{path.relative_to(root)}: keep handlers directly in {directory.relative_to(root)}",
            )
        elif path.name != "__init__.py":
            yield path, None


def check_http(root: Path):
    app = parse(root / "tsunagi/app.py")
    http = root / "tsunagi/http"
    routers = {}
    mounts = defaultdict(list)
    loads_actions = False
    for node in app.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            for item in node.names:
                if node.module == "http.compat" and item.name == "actions":
                    loads_actions = True
                if (node.module or "").startswith("http.v1.") and item.name == "router":
                    routers[node.module.removeprefix("http.v1.")] = item.asname or item.name
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if ast.unparse(call.func) == "app.include_router" and call.args:
                mounts[ast.unparse(call.args[0])].append(node.lineno)

    for path, error in handlers(http / "v1", root):
        if error:
            yield error
            continue
        alias = routers.get(path.stem)
        source = path.relative_to(root)
        if not alias:
            yield (
                f"{source}: In tsunagi/app.py add `from .http.v1.{path.stem} import router "
                f"as {path.stem}_router` and `app.include_router({path.stem}_router)`."
            )
        elif not mounts[alias]:
            yield f"{source}: Add `app.include_router({alias})` in tsunagi/app.py."
        elif len(mounts[alias]) > 1:
            lines = ", ".join(map(str, mounts[alias]))
            yield (
                f"tsunagi/app.py:{mounts[alias][1]}: {source} mounted {len(mounts[alias])} times "
                f"on lines {lines}. Keep one `app.include_router({alias})`."
            )

    actions = http / "compat/actions"
    init = actions / "__init__.py"
    if not loads_actions:
        yield "tsunagi/app.py: import actions from .http.compat to register AnkiConnect handlers"
    imported = {
        item.name
        for node in parse(init).body
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module is None
        for item in node.names
    }
    for path, error in handlers(actions, root):
        if error:
            yield error
        elif path.stem not in imported:
            yield f"{path.relative_to(root)}: import {path.stem} in {init.relative_to(root)}"


def is_qt_check(path: Path) -> bool:
    for node in ast.walk(parse(path)):
        if isinstance(node, ast.ImportFrom):
            modules = [f"{node.module}.{item.name}" for item in node.names]
        elif isinstance(node, ast.Import):
            modules = [item.name for item in node.names]
        else:
            continue
        if any(
            m.split(".")[0] in {"qt_smoke", "kiso_dev", "aqt", "PyQt6"}
            or m.split(".")[:2] == ["tools", "qt_smoke"]
            for m in modules
        ):
            return True
    return False


def qt_checks(tools: Path):
    checks = {p.stem for p in tools.glob("check_*.py") if is_qt_check(p)}
    if stale := MANUAL_QT - checks:
        raise ValueError(f"Remove stale manual Qt exceptions: {sorted(stale)}")
    if not checks - MANUAL_QT:
        raise ValueError("No automated Qt checks discovered")
    return sorted(checks - MANUAL_QT)


def problems():
    yield from check_http(ROOT)
    try:
        qt_checks(ROOT / "tools")
    except ValueError as exc:
        yield str(exc)
    try:
        build.suites()
    except ValueError as exc:
        yield str(exc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--list-qt"]:
        print(*qt_checks(ROOT / "tools"), sep="\n")
        sys.exit(0)
    errors = list(problems())
    if errors:
        sys.exit("\n".join(errors))
    print(
        "Routes, AnkiConnect actions and Qt checks passed. "
        "Shared client examples match the saved OpenAPI snapshot."
    )
