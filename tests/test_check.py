"""Guard against saved test filters and tests that silently do nothing."""

import json
import shutil
import subprocess
import sys

import pytest

from tools import check


@pytest.fixture(autouse=True)
def without_plugins(monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "1")


@pytest.mark.parametrize("config", ["pyproject.toml", "pytest.ini", "tests/pytest.ini"])
@pytest.mark.parametrize("narrowed", ["-k kept", "--ignore=tests/test_broken.py"])
def test_saved_filters_cannot_narrow_the_full_run(tmp_path, monkeypatch, config, narrowed):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_kept.py").write_text("def test_kept(): pass\n")
    broken = tmp_path / "tests/test_broken.py"
    broken.write_text("def test_broken(): assert False\n")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    if config == "pyproject.toml":
        text = f'[tool.pytest.ini_options]\naddopts = "{narrowed}"\n'
    else:
        text = f"[pytest]\naddopts = {narrowed}\n"
    (tmp_path / config).write_text(text)
    monkeypatch.setattr(check, "ROOT", tmp_path)

    assert check.backend_tests() == pytest.ExitCode.TESTS_FAILED
    broken.write_text("def test_broken(): pass\n")
    assert check.backend_tests() == pytest.ExitCode.OK


@pytest.mark.parametrize(
    "source, warning",
    [
        pytest.param(
            "def test_value(): return 1 == 2\n", "PytestReturnNotNoneWarning", id="returned"
        ),
        pytest.param(
            """
class TestValue:
    def __init__(self): pass
    def test_value(self): assert False
""",
            "PytestCollectionWarning",
            id="uncollected",
        ),
        pytest.param(
            "class TestValue:\n    def test_value(self): assert 1 == 1\n", None, id="valid"
        ),
    ],
)
def test_pytest_warning_policy(tmp_path, source, warning):
    path = tmp_path / "test_sample.py"
    # A passing neighbour keeps "no tests collected" from causing the failure.
    path.write_text(source + "\ndef test_neighbour(): pass\n")
    command = [sys.executable, "-m", "pytest", "-q", "-o", "addopts="]
    command += ["-c", str(check.ROOT / "pyproject.toml"), "--rootdir", str(tmp_path), str(path)]
    result = subprocess.run(
        command,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) == (warning is None), result.stdout
    assert warning is None or warning in result.stdout, result.stdout


@pytest.mark.skipif(not shutil.which("npm"), reason="needs Node")
@pytest.mark.parametrize(
    "script, options, empty",
    [
        pytest.param('node --test "tset/*.test.mjs"', "", True, id="misspelled"),
        pytest.param("node --version", "", True, id="no-runner"),
        pytest.param('node --test "test/*.test.mjs"', "--test-only", False, id="filtered"),
    ],
)
def test_client_run_cannot_skip_its_tests(tmp_path, monkeypatch, script, options, empty):
    # A space in the path must survive npm and NODE_OPTIONS.
    client = tmp_path / "client files"
    for folder in ("node_modules", "test", "dist"):
        (client / folder).mkdir(parents=True)
    (client / "dist/index.js").touch()
    test = client / "test/sample.test.mjs"
    test.write_text('import { test } from "node:test";\ntest("sample", () => { throw 1; });\n')
    manifest = {"scripts": {"clean": "node --version", "test": script}}
    (client / "package.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(check, "CLIENT", client)
    monkeypatch.setattr(check, "verify_policy", lambda *args: None)
    monkeypatch.setenv("NODE_OPTIONS", options)

    if empty:
        with pytest.raises(SystemExit, match="without running any client tests"):
            check.client_check([], [])
        return
    assert check.client_check([], []) == 1
    test.write_text('import { test } from "node:test";\ntest("sample", () => {});\n')
    assert check.client_check([], []) == 0
