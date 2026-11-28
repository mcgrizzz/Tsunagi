"""Workarounds for Anki behaviour that slows requests down. Each returns its undo,
which the add-on's teardown runs, so a reload leaves nothing behind."""
from __future__ import annotations

from typing import Any, Callable


def redraw_only_when_seen(mw: Any) -> Callable[[], None]:
    """Don't redraw a minimized Anki's screen after every change.

    After each change, Anki redraws its current screen (the deck list) when its
    main window has the keyboard focus (`AnkiQt.on_operation_did_execute`:
    `current_window() == self`). Qt keeps the focus it gives the window at start
    until Windows deactivates it, so an Anki started minimized (a shortcut set to
    Run: Minimized) counts as focused while minimized, and every write pays for
    a redraw nobody sees: the mining benchmark took 614 ms that way against 295
    with Anki unfocused (backlog 6.161). While minimized, the screen is only
    marked out of date; when the window is restored, Anki's own focus handler
    redraws what is."""
    import aqt.main
    from aqt.qt import QEvent, QObject

    original = aqt.main.current_window

    def current_window() -> Any:
        window = original()
        return None if window is mw and mw.isMinimized() else window

    class Restored(QObject):
        def eventFilter(self, obj: Any, event: Any) -> bool:
            if event.type() == QEvent.Type.WindowStateChange and not mw.isMinimized():
                on_focus = getattr(mw, "on_focus_did_change", None)
                if on_focus is not None:
                    on_focus(mw, None)   # redraws only a screen marked out of date
            return False

    restored = Restored(mw)
    aqt.main.current_window = current_window
    mw.installEventFilter(restored)

    def undo() -> None:
        if aqt.main.current_window is current_window:
            aqt.main.current_window = original
        mw.removeEventFilter(restored)
        restored.deleteLater()

    return undo
