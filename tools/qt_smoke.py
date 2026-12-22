# isort: off
# kiso_dev.harness sets Qt up for offscreen use before aqt loads, so it comes first.
from kiso_dev import harness
from kiso_dev.harness import addon, js, pump, until  # noqa: F401  (re-exported for the checks)

import importlib
import sys
from pathlib import Path

import aqt  # noqa: F401  (re-exported for the checks)
# isort: on


def tsunagi(module: str):
    return importlib.import_module(f"{addon().__name__}.tsunagi.{module}")


def wait_for_editor(app, editor):
    def ready():
        result = []
        editor.web.page().runJavaScript("typeof saveNow === 'function'", result.append)
        until(app, lambda: bool(result))
        return result[0]

    until(app, ready)


def run(check, description):
    name = Path(sys.argv[0]).stem
    harness.run(
        lambda app, shots, base: check(app, shots / f"{name}.png" if shots else None), description
    )
