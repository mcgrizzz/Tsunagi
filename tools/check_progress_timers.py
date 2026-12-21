"""Tsunagi's writes leave no timers behind on Anki's main window (backlog 6.175).

For each operation run with progress, Anki's ProgressManager makes two timers
as children of the main window and never deletes them, so a session of writes
grows the window's children without end. Tsunagi's workaround
(`adapters/anki_fixes.py` `free_progress_timers`) moves them onto the
operation's progress window, which Anki deletes once the operation is done.
Checked for quick writes (the window never shown), for an operation long
enough that Anki shows its progress window (`_on_show_timer`), and for
Tsunagi's own event-stream timers across server restarts."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import addon, run, until

import socket
import sys
import threading

import aqt
import aqt.utils
import httpx
from aqt.qt import QCoreApplication, QEvent
# isort: on

WRITES = 200


def check(app, shots, base):
    mw = aqt.mw
    server = sys.modules[addon().__name__ + ".tsunagi.app"]
    config = sys.modules[addon().__name__ + ".tsunagi.adapters.config"]
    url = server.server_url()
    assert url, "the server didn't start at profile open"
    port = int(url.rsplit(":", 1)[1])

    def bound():
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) == 0

    until(app, bound, 30, "the server never took its port")

    def settled():
        """The main window's child count once Anki is idle and deferred deletes are done."""
        for _ in range(3):
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        return len(mw.children())

    def writes(n):
        errors = []

        def send():
            with httpx.Client(timeout=60) as client:
                for i in range(n):
                    r = client.post(
                        url + "/v1/notes",
                        json={
                            "deckName": "Default",
                            "noteTypeName": "Basic",
                            "fields": {"Front": f"tsunagi-timers-{i}", "Back": "x"},
                        },
                    )
                    if r.status_code != 200:
                        errors.append(r.status_code)

        t = threading.Thread(target=send)
        t.start()
        until(app, lambda: not t.is_alive(), 300, "the writes never finished")
        assert not errors, errors
        until(app, lambda: mw.progress._levels == 0, 30, "an operation never finished")

    writes(3)  # anything made once (the first operation's lazy setup) is made now
    before = settled()
    writes(WRITES)
    after = settled()
    assert after - before <= 2, f"{WRITES} writes left {after - before} children on the main window"
    print(f"PASS: {WRITES} writes, main window children {before} -> {after}", flush=True)

    # Long enough to show the progress window: Anki drops _show_timer in _on_show_timer.
    mw.show()
    mw.activateWindow()
    mw.web.setFocus()
    until(app, lambda: aqt.utils.current_window() is mw, 10, "Anki's window never took the focus")
    before = settled()
    mw.progress.start(parent=mw, immediate=True)
    until(app, lambda: mw.progress._show_timer is None, 10, "Anki never showed its progress window")
    mw.progress.finish()
    until(
        app,
        lambda: mw.progress._levels == 0 and mw.progress._win is None,
        10,
        "the progress window never closed",
    )
    after = settled()
    assert after == before, (
        f"a shown progress window left {after - before} children on the main window"
    )
    print("PASS: an operation that showed its progress window leaves nothing", flush=True)

    # Tsunagi's own: the event stream's two timers go when the server stops.
    before = settled()
    for i in range(3):
        done = []
        server.stop_server_then(mw, done.append)
        until(app, lambda done=done: done, 40, "the server never stopped")
        assert done == [True], done
        until(app, lambda: config._bindable("127.0.0.1", port), 60, "the port stayed taken")
        server.start_server(mw)
        assert server.server_url(), f"the server didn't start again (restart {i + 1})"
        until(app, bound, 30, "the restarted server never took its port")
    after = settled()
    assert after == before, (
        f"three server restarts left {after - before} children on the main window"
    )
    print("PASS: restarting the server leaves nothing", flush=True)

    # Whether Anki itself still leaks them, bypassing the workaround: a note for
    # when Tsunagi can drop it, not a failure.
    progress = mw.progress
    before = settled()
    type(progress).start(progress, parent=mw)
    progress.finish()
    until(app, lambda: progress._levels == 0, 10, "the operation never finished")
    print(
        f"NOTE: without the workaround this Anki leaves {settled() - before} timers per operation",
        flush=True,
    )


if __name__ == "__main__":
    run(check, __doc__)
