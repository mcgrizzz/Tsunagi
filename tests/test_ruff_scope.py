"""File selection for the local check, including the opt-in Git hook's snapshot."""

import os
import shutil
import subprocess

import pytest

from tools.check import ruff_files

pytestmark = pytest.mark.skipif(not shutil.which("ruff"), reason="needs Ruff for file discovery")
LINT = ["ruff", "check", "--isolated", "--no-cache"]


@pytest.mark.skipif(not shutil.which("git"), reason="needs a Git index")
def test_ignore_rules_protect_private_files_but_cannot_hide_tracked_code(tmp_path, monkeypatch):
    # Never inherit a caller's repository or alternate index.
    git_dir = tmp_path / ".git"
    monkeypatch.setenv("GIT_DIR", str(git_dir))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_INDEX_FILE", str(git_dir / "index"))
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name in ("tracked.py", "gone.py", "new file.py", "private.py", "scratch.py"):
        (tmp_path / name).touch()
    subprocess.run(["git", "add", "-f", "tracked.py", "gone.py"], cwd=tmp_path, check=True)
    (tmp_path / "gone.py").unlink()
    (tmp_path / ".gitignore").write_text("tracked.py\nprivate.py\n")
    (tmp_path / ".ignore").write_text("scratch.py\n")

    assert set(ruff_files(tmp_path, LINT, write=True)) == {"./tracked.py", "./new file.py"}


def test_exported_index_ignores_local_filters_and_never_formats(tmp_path):
    (tmp_path / ".ignore").write_text("tracked.py\n")
    (tmp_path / "tracked.py").touch()
    assert ruff_files(tmp_path, LINT, write=False) == ["./tracked.py"]
    with pytest.raises(SystemExit, match="Git checkout"):
        ruff_files(tmp_path, LINT, write=True)


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks can require elevation")
def test_link_to_private_source_is_not_a_format_target(tmp_path):
    (tmp_path / "source.py").touch()
    private = tmp_path / "private.txt"
    private.touch()
    (tmp_path / "link.py").symlink_to(private)
    assert ruff_files(tmp_path, LINT, write=False) == ["./source.py"]
