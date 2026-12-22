from __future__ import annotations

import logging

PACKAGE = __name__.rsplit(".", 1)[0]
log = logging.getLogger(PACKAGE)


def set_level(log_level: str) -> None:
    log.setLevel(logging.DEBUG if str(log_level).lower() == "debug" else logging.INFO)
