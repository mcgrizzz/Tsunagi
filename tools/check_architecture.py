"""Check Tsunagi's Python layer boundaries without importing the add-on."""

import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "tsunagi"

# Only these two entry points wire the layers together.
WIRING = {"app.py", "feature.py"}
ALLOWED = {
    "__init__.py": set(),
    "log.py": set(),
    "shared": {"shared", "log"},
    "adapters": {"adapters", "shared", "log", "_kiso"},
    "http": {"http", "adapters", "shared", "log"},
}

# The settings UI displays the live URL and restarts the server after configuration changes.
SETTINGS_IMPORTS = {
    ("adapters/settings_dialog.py", "app.server_url"),
    ("adapters/settings_dialog.py", "app.start_server"),
    ("adapters/settings_dialog.py", "app.stop_server_then"),
    ("adapters/settings_page.py", "app.server_url"),
}


def adapter_message(layer, work):
    if layer in WIRING or "adapters" in ALLOWED.get(layer, ()):
        action = "Call the adapter operation here."
    else:
        action = "Have the caller pass plain values into this layer."
    return f"Keep {work} in tsunagi/adapters/. {action}"


def imports(node, package):
    if isinstance(node, ast.Import):
        for alias in node.names:
            yield alias.name
    elif isinstance(node, ast.ImportFrom):
        base = resolve_name("." * node.level + (node.module or ""), package)
        for alias in node.names:
            yield f"{base}.{alias.name}"


def member_error(layer, name):
    if layer == "adapters":
        return None
    if name in {"db", "executemany", "executescript"}:
        return adapter_message(layer, "database access")
    if layer in WIRING:
        return None
    if name in {"mw", "col", "_backend", "find_cards", "find_notes"}:
        return adapter_message(layer, "Anki objects")
    if name.startswith(("query_op_", "collection_op_")) or name in {
        "call_on_main",
        "call_on_main_interactive",
        "on_main",
        "as_query_op",
        "as_collection_op",
        "__wrapped__",
    }:
        return adapter_message(layer, "collection operation dispatch")
    return None


def import_error(path, target, used):
    layer = path.parts[0]
    external = target.split(".")[0]
    if external == "PyQt6":
        return "Import Qt through aqt.qt in adapters."
    if layer != "adapters" and layer not in WIRING and external in {"anki", "aqt"}:
        return adapter_message(layer, "Anki objects")
    if layer != "adapters" and external in {"sqlite3", "_sqlite3", "apsw"}:
        return adapter_message(layer, "database access")
    if layer == "adapters" and external in {"fastapi", "starlette"}:
        return "Keep HTTP framework imports in the HTTP layer or shared route helpers."
    if layer not in ALLOWED or not target.startswith("tsunagi."):
        return None

    dependency = target.removeprefix("tsunagi.")
    edge = (path.as_posix(), dependency)
    if edge in SETTINGS_IMPORTS:
        used.add(edge)
        return None
    if dependency.split(".")[0] not in ALLOWED[layer]:
        allowed = ", ".join(sorted(ALLOWED[layer])) or "none"
        message = f"{layer} cannot import {dependency}. Allowed layers: {allowed}."
        if layer == "shared":
            return f"{message} Have the caller pass plain values into shared code."
        if layer == "adapters":
            return f"{message} Move reusable logic into tsunagi/shared/."
        return message
    if layer == "http" and dependency.startswith("http."):
        other = dependency.split(".")[1]
        if other in {"v1", "compat"} and path.parts[1] != other:
            return f"Do not import http.{other} here. Share logic via adapters or shared."
    return member_error(layer, dependency.split(".")[-1])


def access_error(layer, node):
    match node:
        case ast.Call() if any(k.arg == "skip_undo_entry" for k in node.keywords):
            return "Omit skip_undo_entry. Skipping undo can clear the user's entire undo history."
        case ast.Call(func=ast.Attribute(attr="execute")) if node.args or node.keywords:
            # SQL execution needs a statement. A plan.execute() call does not supply one.
            return adapter_message(layer, "database access") if layer != "adapters" else None
        case ast.Attribute(attr=name):
            return member_error(layer, name)
        case ast.Call(func=ast.Name(id="getattr"), args=[_, ast.Constant(value=str(name)), *_]):
            return member_error(layer, name)
    return None


def problems(package=PACKAGE):
    used = set()
    for file in sorted(package.rglob("*.py")):
        path = file.relative_to(package)
        if path.parts[0] == "_kiso":
            continue
        if path.parts[0] not in ALLOWED and path.parts[0] not in WIRING:
            yield (
                f"tsunagi/{path.as_posix()}: Choose http, adapters or shared. "
                "Put request handlers in http/, Anki operations in adapters/ "
                "and reusable logic in shared/."
            )
        parent = ".".join(("tsunagi", *path.parent.parts))
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        findings = set()
        for node in ast.walk(tree):
            for target in imports(node, parent):
                if message := import_error(path, target, used):
                    findings.add((node.lineno, message))
            if message := access_error(path.parts[0], node):
                findings.add((node.lineno, message))
        for line, message in sorted(findings):
            yield f"tsunagi/{path.as_posix()}:{line}: {message}"

    for source, target in sorted(SETTINGS_IMPORTS - used):
        yield f"Remove unused settings exception for {source} -> {target}."


if __name__ == "__main__":
    errors = list(problems())
    if errors:
        sys.exit("\n".join(errors))
    print("Architecture checks passed.")
