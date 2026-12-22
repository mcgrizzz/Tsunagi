import errno
import socket
import sys
from typing import Optional, Tuple

from .._kiso import config as kiso_config

ADDON_PACKAGE = __name__.split(".")[0]

DEFAULTS = {
    "enabled": True,
    "host": "127.0.0.1",
    "port": 0,
    "prefer_port": 7777,
    "apps": [],
    "no_key_local_role": "default",
    "no_key_remote_role": "none",
    "roles": {},
    "addon_enabled": {},
    # AnkiConnect's default.
    "cors_allowlist": ["http://localhost"],
    "allowed_hosts": [],
    "log_level": "warning",
    "op_timeout_seconds": 15,
    "media_max_bytes": 67108864,
    "media_fetch_timeout_seconds": 30,
    "defer_unseen_redraws": True,
    "gates": {
        "anki_page_scripts": False,
    },
    "ankiconnect_import_offered": False,
    "ankiconnect_imported_at": None,
    "ankiconnect_ignore_origins": [],
    "ignored_programs": [],
    "config_version": 6,
}
CONFIG_VERSION = DEFAULTS["config_version"]
FREE_FORM = ("roles", "addon_enabled")

DEFAULT_APP = "AnkiConnect key"


def default_app_key(cfg: dict) -> str:
    for app in cfg.get("apps") or []:
        if isinstance(app, dict) and app.get("name") == DEFAULT_APP:
            return str(app.get("key") or "")
    return ""


def with_default_app_key(cfg: dict, key: str) -> list:
    apps, kept = [], {"role": "default"}
    for app in cfg.get("apps") or []:
        if isinstance(app, dict) and app.get("name") == DEFAULT_APP:
            kept = {k: app[k] for k in ("role", "enabled") if k in app} or kept
        else:
            apps.append(app)
    return [{"name": DEFAULT_APP, "key": key, "role": "default", **kept}, *apps] if key else apps


def _v3(cfg: dict) -> None:
    allowlist = cfg.get("cors_allowlist") or []
    if "http://localhost" not in allowlist:
        cfg["cors_allowlist"] = ["http://localhost", *allowlist]


def _v4(cfg: dict) -> None:
    gates = dict(DEFAULTS["gates"])
    gates.update(cfg.get("gates") or {})
    cfg.pop("media_allow_local_path", None)
    cfg["gates"] = gates


def _v5(cfg: dict) -> None:
    cfg.pop("dev_watch_seconds", None)


_V6_GRANTS = {
    "read:models": "read:note_types",
    "write:models": "write:note_types",
    "read:deck_configs": "read:deck_presets",
    "write:deck_configs": "write:deck_presets",
}


def _v6(cfg: dict) -> None:
    roles = cfg.get("roles")
    if not isinstance(roles, dict):
        return
    for spec in roles.values():
        if isinstance(spec, dict) and isinstance(spec.get("grants"), list):
            spec["grants"] = [_V6_GRANTS.get(g, g) for g in spec["grants"]]


def _migrate(cfg: dict) -> Tuple[dict, bool]:
    had_token = "token" in cfg
    migrated, changed = kiso_config.migrate(
        {k: v for k, v in cfg.items() if k != "token"},
        DEFAULTS,
        CONFIG_VERSION,
        [(3, _v3), (4, _v4), (5, _v5), (6, _v6)],
        FREE_FORM,
    )
    return migrated, changed or had_token


def load_config() -> dict:
    from aqt import mw

    return kiso_config.load(mw.addonManager, ADDON_PACKAGE, _migrate)


class CannotStart(RuntimeError):
    """`reason` completes "Tools can't connect: …"; `advice` says what to do about it."""

    def __init__(self, reason: str, advice: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.advice = advice


def network_address() -> Optional[str]:
    """This computer's address on its network. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            address = s.getsockname()[0]
        except OSError:
            return None
    return None if address.startswith(("127.", "0.")) else address


def _check_bind(host: str, port: int) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # As uvicorn binds (asyncio sets SO_REUSEADDR on POSIX only): without it,
    # connections a stopped server closed (TIME_WAIT) make the port look busy
    # on Linux and macOS. On Windows it would allow binding over a live server.
    if sys.platform != "win32":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((host, port))
    except OSError as exc:
        if isinstance(exc, socket.gaierror) or exc.errno == errno.EADDRNOTAVAIL:
            raise CannotStart(
                f"{host} isn't an address of this computer",
                "Under Who can connect, choose this computer only, or other devices too.",
            ) from exc
        if exc.errno == errno.EADDRINUSE:
            raise CannotStart(
                f"port {port} is already in use",
                "Another program or add-on has it, or another copy of Anki is open. "
                "Close it and try again, or choose another port.",
            ) from exc
        if exc.errno == errno.EACCES:
            raise CannotStart(
                f"port {port} isn't available",
                "The system or another program has reserved it. Choose another port.",
            ) from exc
        raise CannotStart(
            f"port {port} on {host} can't be opened ({exc.strerror or exc})",
            "Choose another port or host.",
        ) from exc
    finally:
        s.close()


def _bindable(host: str, port: int) -> bool:
    try:
        _check_bind(host, port)
    except CannotStart:
        return False
    return True


def choose_port(cfg: dict) -> int:
    port = int(cfg.get("port") or 0) or int(cfg.get("prefer_port") or 8765)
    _check_bind(cfg["host"], port)
    return port
