"""Workarounds for Anki behaviour that slows requests down. Each returns its undo,
which the add-on's teardown runs, so a reload leaves nothing behind."""

from __future__ import annotations

import sys
from typing import Any, Callable


def unseen(mw: Any) -> bool:
    """Whether Anki's main window can't be what the user is looking at: it is
    minimized, or on Windows another window has the foreground. Qt's own focus
    can't tell: it keeps the focus it gave the window at start until Windows
    deactivates the window, which never happens if it never had the foreground.
    Windows is asked only on Qt's native Windows platform: elsewhere (offscreen,
    as in the checks) the window id is no window handle."""
    from aqt.qt import QGuiApplication

    if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            window = int(mw.winId())
            return bool(user32.IsIconic(window)) or user32.GetForegroundWindow() != window
        except Exception:  # noqa: S110 (fall back to Qt if the Windows focus check fails)
            pass
    return bool(mw.isMinimized())


def redraw_only_when_seen(mw: Any) -> Callable[[], None]:
    """Don't redraw Anki's screen after every change while nobody looks at it.

    After each change, Anki redraws its current screen (the deck list) when its
    main window has the keyboard focus (`AnkiQt.on_operation_did_execute`:
    `current_window() == self`); otherwise it marks the screen out of date and
    redraws it on focus. Qt keeps the focus it gives the window at start until
    Windows deactivates it, so an Anki that started in the background (at
    login, or from a shortcut set to Run: Minimized, which Anki opens maximized
    behind the other windows) or was minimized straight after start counts as
    focused, and every write pays for a redraw: the mining benchmark took
    589-633 ms that way against 295 (backlog 6.161). While the window is unseen
    (`unseen`), the screen is only marked out of date; once it is seen again,
    Anki's own focus handler redraws what is. Qt may not report that (it
    believes the window had the focus all along), so while a redraw is owed, a
    timer looks every half second, besides the window-state change. The
    `defer_unseen_redraws` setting (on by default, read live) turns it off."""
    import aqt.main
    from aqt.qt import QEvent, QObject, QTimer

    original = aqt.main.current_window
    owed = QTimer(mw)
    owed.setInterval(500)

    def current_window() -> Any:
        window = original()
        from .settings import settings

        if window is mw and settings.get("defer_unseen_redraws", True) and unseen(mw):
            owed.start()  # a redraw is owed once the window is seen again
            return None
        return window

    def maybe_redraw() -> None:
        if owed.isActive() and not unseen(mw):
            owed.stop()
            on_focus = getattr(mw, "on_focus_did_change", None)
            if on_focus is not None:
                on_focus(mw, None)  # redraws only a screen marked out of date

    class Restored(QObject):
        def eventFilter(self, obj: Any, event: Any) -> bool:
            if event.type() == QEvent.Type.WindowStateChange:
                maybe_redraw()
            return False

    restored = Restored(mw)
    owed.timeout.connect(maybe_redraw)
    aqt.main.current_window = current_window
    mw.installEventFilter(restored)

    def undo() -> None:
        if aqt.main.current_window is current_window:
            aqt.main.current_window = original
        owed.stop()
        mw.removeEventFilter(restored)
        restored.deleteLater()
        owed.deleteLater()

    return undo


def free_progress_timers(mw: Any) -> Callable[[], None]:
    """Let Anki's progress timers go with their operation (backlog 6.175).

    For each operation run with progress (every `CollectionOp`, so every Tsunagi
    write), `ProgressManager.start()` makes two timers as children of the main
    window, and neither `finish()` nor `_on_show_timer()` deletes them, so they
    stay until Anki closes: 51 children grew to 49,364 in 75 minutes of writes
    (Anki 26.11; the same code in 26.8 to 26.12b1). Moved onto the operation's
    progress window, they are deleted with it: Anki deletes that window
    (`deleteLater()`) once the operation is done, after it has stopped the
    timers, and whether or not the window was shown. Only when that window
    belongs to the main window: one belonging to a dialog that closes first
    would take the timers with it before Anki stops them."""
    from aqt.qt import QTimer

    progress = mw.progress
    original = progress.start

    def start(*args: Any, **kwargs: Any) -> Any:
        window = original(*args, **kwargs)
        if window is not None and window.parent() is mw:
            for name in ("_busy_cursor_timer", "_show_timer"):
                timer = getattr(progress, name, None)
                if isinstance(timer, QTimer) and timer.parent() is mw:
                    timer.setParent(window)
        return window

    progress.start = start

    def undo() -> None:
        if progress.__dict__.get("start") is start:
            del progress.start  # back to the class's own

    return undo
