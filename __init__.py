import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent

if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from .tsunagi._kiso import vendor  # noqa: E402

SHARED = vendor.add_to_path(BASE)
CRITICAL = ("fastapi", "starlette", "pydantic", "uvicorn")

from .tsunagi.log import log  # noqa: E402


def _log_vendor_conflicts() -> None:
    try:
        clashes = vendor.find_clashes(SHARED, CRITICAL)
        if clashes:
            log.warning(
                "Vendored modules already imported from elsewhere, their versions win: %s",
                "; ".join(f"{c.name} ({c.file})" for c in clashes),
            )
    except Exception:
        log.debug("Could not check for conflicting imports", exc_info=True)


_log_vendor_conflicts()

try:
    from aqt import gui_hooks, mw  # noqa: F401
except ImportError:
    mw = None

addon = None

if mw is not None:
    from .tsunagi._kiso.addon import Addon

    def _vendor_refusal():
        try:
            _log_vendor_conflicts()
            blocking = [c for c in vendor.find_clashes(SHARED, CRITICAL) if c.blocks]
            return (
                vendor.refusal("Tsunagi", blocking, vendor.addon_name(mw.addonManager))
                if blocking
                else None
            )
        except Exception:
            log.exception("Vendor check failed")
            return None

    def _start():
        from .tsunagi.feature import Feature

        return Feature(mw, __name__, _vendor_refusal)

    def _settings():
        from .tsunagi.adapters.settings_page import open_settings

        open_settings(mw)

    def _config(_addon):
        from .tsunagi.adapters.settings import apply_config

        # Anki already wrote it.
        apply_config(mw, mw.addonManager.getConfig(__name__) or {}, write=False)

    _switch = None

    def _toggled(_addon, enabled):
        global _switch
        from .tsunagi.adapters.addon_toggle import ServerSwitch, ask_to_stop

        if _switch is None:
            _switch = ServerSwitch(
                running=_server_running,
                ask_to_stop=lambda: ask_to_stop(mw.app.activeWindow() or mw),
                stop=_stop_now,
                start=_start_again,
            )
        _switch(enabled)

    def _server_running() -> bool:
        from .tsunagi.app import server_url

        return server_url() is not None

    def _stop_now() -> None:
        from aqt.utils import tooltip

        from .tsunagi.app import stop_server_then

        stop_server_then(
            mw,
            lambda ok: tooltip(
                "Tsunagi's server stopped."
                if ok
                else "Tsunagi's server is still stopping; restart Anki if its port stays taken."
            ),
        )

    def _start_again() -> None:
        from aqt.utils import tooltip

        from .tsunagi.app import server_url, start_server

        start_server(mw)
        if server_url():
            tooltip("Tsunagi's server is running again.")

    addon = Addon(
        __name__,
        inner="tsunagi",
        start=_start,
        stop=lambda feature: feature.teardown(),
        settings=_settings,
        menu="🔗 Tsunagi",
        on_config=_config,
        on_toggle=_toggled,
        log_also=("uvicorn",),
    )
    addon.install()


def reload_addon() -> str:
    if addon is None:
        return "not running inside Anki"
    from aqt.utils import tooltip

    return addon.reload(then=lambda message: tooltip(f"Tsunagi: {message}", period=3000))
