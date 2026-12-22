"""
Anki's own `day_did_change` can't be relied on alone (26.08, 26.09; reported upstream): it isn't
fired while the reviewer is open, and its timer keeps the old "next day starts at" hour after a
change in Preferences or by sync.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from .events import DAY_CHANGED, broker

MARGIN = 1.0


class DayWatch:
    def __init__(self, col: Any, restart_timer: Callable[[float], None]) -> None:
        self.col = col
        self.restart_timer = restart_timer
        self.day = col.sched.today
        self._arm()

    def check(self) -> None:
        """Reading today also unburies, as Anki's own check does."""
        if broker.day_watch is not self:
            return
        try:
            day = self.col.sched.today
        except Exception:
            return
        if day != self.day:
            self.day = day
            broker.publish(DAY_CHANGED)
            if broker.scanner is not None:
                broker.scanner.mark_counts()
        self._arm()

    def _arm(self) -> None:
        self.restart_timer(max(self.col.sched.day_cutoff - time.time(), 0.0) + MARGIN)


def check_after(changes: Any) -> None:
    if broker.day_watch is not None and getattr(changes, "config", False):
        broker.day_watch.check()
