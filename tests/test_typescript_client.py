"""The TypeScript client (packages/typescript) against the real server: the
client moves with the API. Skips unless Node and the built client are here
(CI's client job builds it); `npm test` there checks the client on its own."""

import shutil
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from live_server import live_server

from tsunagi.adapters.events import broker

CLIENT = Path(__file__).resolve().parents[1] / "packages" / "typescript"


@pytest.mark.skipif(
    not shutil.which("node") or not (CLIENT / "dist" / "index.js").exists(),
    reason="needs Node and the built client (npm ci && npm run build in packages/typescript)",
)
def test_the_client_works_against_the_server(col, reset_settings, monkeypatch, tmp_path):
    import aqt

    from tsunagi.app import app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(aqt.mw, "pm", SimpleNamespace(name="Client"), raising=False)
    with live_server(app) as url:
        broker.start_session(col)
        try:
            run_client(["node", str(CLIENT / "test" / "live.mjs"), url], reset_settings)
        finally:
            broker.begin_drain()


def run_client(command, settings, *, timeout=60):
    lines = []
    expired = threading.Event()
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as node:
        # A stalled watch can keep stdout open forever, before wait() is reached.
        def expire():
            expired.set()
            node.kill()

        watchdog = threading.Timer(timeout, expire)
        watchdog.start()
        try:
            for line in node.stdout:
                lines.append(line)
                if line.strip() == "WATCHING":
                    settings.update(no_key_local_role="everything")
            status = node.wait()
        finally:
            watchdog.cancel()
            watchdog.join()
            if node.poll() is None:
                node.kill()

    output = "".join(lines)
    markers = [line.strip() for line in lines if line.strip() in {"WATCHING", "LIVE OK"}]
    if expired.is_set():
        phase = "after WATCHING" if "WATCHING" in markers else "before WATCHING"
        raise TimeoutError(f"Live client exceeded {timeout}s {phase}\n{output}")
    assert status == 0, output
    assert markers == ["WATCHING", "LIVE OK"], output


def test_silent_client_cannot_block_the_suite():
    command = [sys.executable, "-c", "import time; time.sleep(5)"]
    with pytest.raises(TimeoutError, match="Live client exceeded"):
        run_client(command, {}, timeout=0.1)


def test_live_client_must_exercise_the_access_watch():
    with pytest.raises(AssertionError, match="LIVE OK"):
        run_client([sys.executable, "-c", "print('LIVE OK')"], {})
