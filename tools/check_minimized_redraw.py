"""A minimized Anki doesn't redraw its deck list after every change (backlog 6.161).

Anki redraws its screen after a change while its main window has the keyboard
focus, and Qt keeps that focus while the window is minimized when Windows never
deactivated it (Anki started minimized). Tsunagi's workaround
(`adapters/anki_fixes.py`) makes a minimized Anki only mark the deck list out
of date, and redraw it once the window is restored; with the setting
`defer_unseen_redraws` off, Anki redraws as it does without Tsunagi."""

# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev.harness import addon, run, until

import socket
import sys
import threading

import aqt
import aqt.main
import aqt.utils
import httpx
from aqt.qt import Qt
# isort: on


def check(app, shots, base):
    mw = aqt.mw
    server = sys.modules[addon().__name__ + ".tsunagi.app"]
    settings = sys.modules[addon().__name__ + ".tsunagi.adapters.settings"].settings
    url = server.server_url()
    assert url, "the server didn't start at profile open"
    port = int(url.rsplit(":", 1)[1])

    def bound():
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) == 0

    until(app, bound, 30, "the server never took its port")
    until(app, lambda: mw.state == "deckBrowser", 30, "Anki never showed the deck list")

    redraws = []
    original = mw.deckBrowser.refresh

    def counted():
        redraws.append(1)
        return original()

    mw.deckBrowser.refresh = counted

    def add_note(word):
        box = []

        def send():
            try:
                box.append(
                    httpx.post(
                        url + "/v1/notes",
                        json={
                            "deckName": "Default",
                            "noteTypeName": "Basic",
                            "fields": {"Front": word, "Back": "x"},
                        },
                        timeout=60,
                    ).status_code
                )
            except Exception as exc:
                box.append(repr(exc))

        t = threading.Thread(target=send)
        t.start()
        until(app, lambda: not t.is_alive(), 30, "the write never finished")
        assert box == [200], box
        app.processEvents()

    # Focused, as at start: a change redraws the deck list.
    mw.show()
    mw.activateWindow()
    mw.web.setFocus()
    until(app, lambda: aqt.utils.current_window() is mw, 10, "Anki's window never took the focus")
    add_note("tsunagi-redraw-1")
    until(app, lambda: redraws, 10, "a change while focused didn't redraw the deck list")
    print("PASS: a change while focused redraws the deck list", flush=True)

    # Minimized with the focus Qt gave it: a change only marks the deck list out of date.
    mw.setWindowState(Qt.WindowState.WindowMinimized)
    until(app, mw.isMinimized, 10, "the window never minimized")
    assert aqt.utils.current_window() is mw, (
        "Qt dropped the focus; the stale-focus case isn't reproduced"
    )
    assert aqt.main.current_window() is None, "the workaround isn't installed"
    redraws.clear()
    for i in range(3):
        add_note(f"tsunagi-redraw-min-{i}")
    assert not redraws, f"{len(redraws)} redraws while minimized"
    print("PASS: three changes while minimized redraw nothing", flush=True)

    # Restored: the deck list is redrawn once, being out of date.
    mw.setWindowState(Qt.WindowState.WindowNoState)
    until(app, lambda: not mw.isMinimized(), 10, "the window never restored")
    until(app, lambda: redraws, 10, "restoring the window didn't redraw the out-of-date deck list")
    assert len(redraws) == 1, f"{len(redraws)} redraws on restore"
    print("PASS: restoring the window redraws the deck list once", flush=True)

    # The setting off: Anki as it is, redrawing after a change while minimized.
    settings.update(defer_unseen_redraws=False)
    mw.setWindowState(Qt.WindowState.WindowMinimized)
    until(app, mw.isMinimized, 10, "the window never minimized")
    redraws.clear()
    add_note("tsunagi-redraw-off")
    until(
        app,
        lambda: redraws,
        10,
        "with defer_unseen_redraws off, a change while minimized didn't redraw",
    )
    settings.update(defer_unseen_redraws=True)
    print("PASS: with the setting off, a change while minimized redraws, as in Anki", flush=True)


if __name__ == "__main__":
    run(check, __doc__)
