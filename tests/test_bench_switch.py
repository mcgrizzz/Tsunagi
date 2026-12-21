"""The benchmark switcher must verify Anki has closed before changing add-ons."""

import subprocess
import sys

import pytest

from tools import bench_switch


def test_failed_process_lookup_does_not_mean_anki_is_closed(monkeypatch):
    run = subprocess.run

    def failed_tasklist(command, **options):
        assert command[0] == "tasklist"
        return run([sys.executable, "-c", "raise SystemExit(1)"], **options)

    monkeypatch.setattr(subprocess, "run", failed_tasklist)
    with pytest.raises(subprocess.CalledProcessError):
        bench_switch.anki_running()
