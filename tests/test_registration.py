"""Discover new files independently of what the application and test runners loaded."""

import sys
from collections import Counter

import pytest
from fastapi.routing import APIRoute

from packages.spec.cases.source import build
from tools import check_registration as checks
from tsunagi.app import app
from tsunagi.http.compat.registry import registry


def test_each_native_route_is_mounted_once():
    def key(route):
        return route.path, frozenset(route.methods), route.endpoint

    mounted = Counter(key(route) for route in app.routes if isinstance(route, APIRoute))
    for path in (checks.ROOT / "tsunagi/http/v1").glob("*.py"):
        if path.name == "__init__.py":
            continue
        module = sys.modules.get(f"tsunagi.http.v1.{path.stem}")
        assert module is not None, f"{path.name} was never loaded by tsunagi/app.py"
        for route in module.router.routes:
            if isinstance(route, APIRoute):
                assert mounted[key(route)] == 1, f"Check {path.name} registration for {route.path}"


def test_every_action_function_is_registered():
    for path in (checks.ROOT / "tsunagi/http/compat/actions").glob("*.py"):
        if path.name == "__init__.py":
            continue
        module = sys.modules.get(f"tsunagi.http.compat.actions.{path.stem}")
        assert module is not None, f"Import {path.stem} in compat/actions/__init__.py"
        for name, handler in vars(module).items():
            if name.startswith("ac_") and getattr(handler, "__module__", None) == module.__name__:
                action = name.removeprefix("ac_")
                assert registry.is_registered(action), f"Register {name} in {path.name}"
                assert registry._handlers[action][0] is handler, name


def test_skipped_imports_and_a_router_imported_but_never_mounted(tmp_path):
    http = tmp_path / "tsunagi/http"
    actions = http / "compat/actions"
    actions.mkdir(parents=True)
    (actions / "__init__.py").write_text("from . import notes\n")
    (actions / "notes.py").touch()
    (actions / "missing.py").touch()
    (http / "v1").mkdir()
    (http / "v1/cards.py").touch()
    (http / "v1/notes.py").touch()
    (http.parent / "app.py").write_text(
        "from .http.compat import actions\n"
        "from .http.v1.cards import router as cards\n"
        "from .http.v1.notes import router as notes\n"
        "app.include_router(cards)\n"
        "# app.include_router(notes)\n"
    )
    errors = list(checks.check_http(tmp_path))
    assert len(errors) == 2
    assert "notes.py" in errors[0] and "missing.py" in errors[1]

    for directory in (http / "v1", actions):
        (directory / "nested").mkdir()
        (directory / "nested/cards.py").touch()
    errors = list(checks.check_http(tmp_path))
    assert sum("nested/cards.py" in error for error in errors) == 2


def test_new_qt_checks_run_automatically_except_explicit_manual_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(checks, "MANUAL_QT", {"check_manual"})
    for name in ("manual", "second", "first"):
        (tmp_path / f"check_{name}.py").write_text("from qt_smoke import run\n")
    (tmp_path / "check_other.py").write_text("# import aqt\n")
    (tmp_path / "check_third.py").write_text("from tools.qt_smoke import run\n")
    (tmp_path / "check_fourth.py").write_text("from tools import qt_smoke as harness\n")
    (tmp_path / "check_fifth.py").write_text("import tools.qt_smoke\n")
    assert checks.qt_checks(tmp_path) == [
        "check_fifth",
        "check_first",
        "check_fourth",
        "check_second",
        "check_third",
    ]
    (tmp_path / "check_manual.py").write_text("")
    with pytest.raises(ValueError, match="check_manual"):
        checks.qt_checks(tmp_path)


def test_new_client_suite_is_built_without_editing_a_list(tmp_path):
    (tmp_path / "build.py").touch()
    (tmp_path / "extra.py").write_text('cases = [{"name": "new case"}]\n')
    assert build.discover(tmp_path)["extra"] == [{"name": "new case"}]


@pytest.mark.parametrize("cases", [[], [{"name": "same"}, {"name": "same"}]])
def test_empty_and_duplicate_client_cases_fail(tmp_path, cases):
    (tmp_path / "extra.py").write_text(f"cases = {cases!r}\n")
    with pytest.raises(ValueError, match="extra.py"):
        build.discover(tmp_path)
