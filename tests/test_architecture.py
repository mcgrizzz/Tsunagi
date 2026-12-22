"""Exercise the shipped source tree and both sides of each architecture boundary."""

import pytest

from tools import check_architecture as architecture


@pytest.fixture
def check(tmp_path, monkeypatch):
    monkeypatch.setattr(architecture, "SETTINGS_IMPORTS", set())

    def scan(path, source):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source, encoding="utf-8")
        return list(architecture.problems(tmp_path))

    return scan


@pytest.mark.parametrize(
    "path, source, message",
    [
        ("utils.py", "pass", "Choose http, adapters or shared"),
        ("extra/plugin.py", "pass", "Choose http, adapters or shared"),
        ("log.py", "from .adapters import ops", "cannot import adapters"),
        ("__init__.py", "from . import app", "cannot import app"),
        ("shared/foo.py", "import tsunagi.adapters.ops as ops", "cannot import adapters"),
        ("shared/schemas/foo.py", "from ... import http", "cannot import http"),
        ("adapters/anki/foo.py", "def run():\n    from ...http import v1", "cannot import http"),
        ("adapters/foo.py", "from fastapi import Request", "HTTP framework"),
        ("http/v1/foo.py", "from ..compat import registry", "http.compat"),
        ("http/compat/actions/foo.py", "from ...v1.cards import router", "http.v1"),
        ("http/v1/foo.py", "from ...adapters.ops import mw as window", "Anki objects"),
        ("http/v1/foo.py", "from ... import app", "cannot import app"),
        ("http/v1/foo.py", "from anki import collection", "Anki objects"),
        ("shared/foo.py", "import aqt.qt as qt", "Anki objects"),
        ("adapters/foo.py", "from PyQt6.QtCore import QObject", "aqt.qt"),
        ("http/v1/foo.py", "from ...adapters.ops import call_on_main as run", "dispatch"),
        ("http/v1/foo.py", "ops.call_on_main_interactive(work)", "dispatch"),
        ("http/v1/foo.py", "@ops.on_main\ndef run(): pass", "dispatch"),
        ("http/v1/foo.py", "def count(col):\n    return col.db.scalar('select 1')", "database"),
        ("app.py", "connection.execute('select 1')", "database"),
        ("shared/foo.py", "from sqlite3 import connect", "database"),
        ("http/compat/actions/foo.py", "getattr(handle, 'db')", "database"),
        ("shared/foo.py", "mw.col.get_note(42)", "Anki objects"),
        ("http/v1/foo.py", "col.find_cards('')", "Anki objects"),
        ("http/v1/foo.py", "collection.find_cards('')", "Anki objects"),
        ("http/v1/foo.py", "handle.execute('select 1')", "database"),
        ("http/v1/foo.py", "handle.execute(sql, params)", "database"),
        ("adapters/anki/foo.py", "col.update_card(card, skip_undo_entry=True)", "undo history"),
        ("adapters/anki/foo.py", "col.update_note(note, skip_undo_entry=flag)", "undo history"),
        ("http/v1/foo.py", "from ...adapters.ops import query_op_run_async as run", "dispatch"),
        ("http/v1/foo.py", "ops.collection_op_call(write)", "dispatch"),
        ("http/v1/foo.py", "create_notes.__wrapped__(col, notes)", "operation dispatch"),
    ],
)
def test_forbidden_access(check, path, source, message):
    errors = check(path, source)
    assert any(error.startswith(f"tsunagi/{path}:") and message in error for error in errors)


@pytest.mark.parametrize(
    "path, source",
    [
        ("shared/sql_query.py", "sql = 'select id from cards'  # The adapter calls col.db.all"),
        ("adapters/anki/foo.py", "from ...shared import errors\ncol.db.execute(sql, *row)"),
        ("http/v1/foo.py", "from ...adapters.anki import collection\ncollection.active_profile()"),
        ("http/v1/foo.py", "return_value = fsrs.submit_job(body)"),
        ("shared/foo.py", "def clean(col):\n    return col.strip()"),
        ("shared/foo.py", "from .tasks import execute"),
        ("http/v1/foo.py", "result = plan.execute()"),
        ("adapters/anki/foo.py", "col.update_card(card)"),
        ("http/compat/actions/foo.py", "from ..registry import registry"),
        ("adapters/dialog.py", "from aqt.qt import QObject\nops.call_on_main(work)"),
        ("feature.py", "broker.start_session(mw.col)"),
        ("_kiso/vendor.py", "import sqlite3"),
    ],
)
def test_allowed_access(check, path, source):
    assert check(path, source) == []


def test_repair_advice_respects_the_callers_layer(check):
    source = "def count(col):\n    return col.db.scalar('select 1')"
    shared = check("shared/count.py", source)[0]
    assert "shared/count.py:2:" in shared and "pass plain values" in shared
    http = check("http/v1/count.py", source)
    assert any("http/v1/count.py:2:" in error and "Call the adapter" in error for error in http)


def test_settings_exception_is_specific_and_must_still_be_needed(check, monkeypatch):
    path = "adapters/settings_page.py"
    monkeypatch.setattr(architecture, "SETTINGS_IMPORTS", {(path, "app.server_url")})
    assert check(path, "from ..app import server_url") == []
    errors = check(path, "from ..app import server_url, start_server")
    assert len(errors) == 1 and "cannot import app.start_server" in errors[0]
    assert "unused settings exception" in check(path, "")[0]
