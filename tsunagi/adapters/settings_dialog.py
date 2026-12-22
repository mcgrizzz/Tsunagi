from __future__ import annotations

import re
import secrets
from datetime import datetime
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from .config import ADDON_PACKAGE, DEFAULTS
from .settings import apply_config

MIB = 1024 * 1024


def generate_api_key() -> str:
    return secrets.token_urlsafe(24)


class Field(NamedTuple):
    key: str
    section: str
    kind: str
    label: str
    restart: bool = False
    tooltip: str = ""
    minimum: int = 0
    maximum: int = 0
    choices: Tuple[str, ...] = ()


FIELDS: Tuple[Field, ...] = (
    Field(
        "enabled",
        "Connection",
        "bool",
        "Enable Tsunagi server",
        restart=True,
        tooltip="When off, the API server does not start with Anki.",
    ),
    Field(
        "port",
        "Connection",
        "int",
        "Port",
        restart=True,
        minimum=0,
        maximum=65535,
        tooltip="The port to listen on. Startup fails loudly if it is busy.",
    ),
    Field(
        "prefer_port",
        "Connection",
        "int",
        "Port",
        restart=True,
        minimum=1,
        maximum=65535,
        tooltip="The port to listen on. Startup fails loudly if it is busy.",
    ),
    Field(
        "host",
        "Access",
        "text",
        "Host",
        restart=True,
        tooltip="Bind address. 127.0.0.1 keeps the API local-only.",
    ),
    Field(
        "allowed_hosts",
        "Access",
        "cors_list",
        "Other host names",
        tooltip="Names this computer is reached by through a proxy on it, such as "
        "Tailscale Serve. One per line. Applies immediately.",
    ),
    Field(
        "cors_allowlist",
        "Access",
        "cors_list",
        "Websites that can use Anki",
        tooltip='Websites allowed to call the API from a browser. "*" allows all; '
        '"http://localhost" also covers 127.0.0.1 and browser '
        "extensions. Applies immediately.",
    ),
    Field(
        "log_level",
        "Advanced",
        "choice",
        "Log level",
        restart=True,
        tooltip="How much Tsunagi writes to its log files.",
        choices=("critical", "error", "warning", "info", "debug"),
    ),
    Field(
        "op_timeout_seconds",
        "Advanced",
        "int",
        "Operation timeout (seconds)",
        minimum=1,
        maximum=600,
        tooltip="How long a request waits while Anki is busy, before it fails.",
    ),
    Field(
        "media_max_bytes",
        "Advanced",
        "mib",
        "Max upload size",
        minimum=1,
        maximum=4096,
        tooltip="The largest media file a tool can add.",
    ),
    Field(
        "media_fetch_timeout_seconds",
        "Advanced",
        "int",
        "Download timeout (seconds)",
        minimum=1,
        maximum=600,
        tooltip="How long Tsunagi waits for a media file it downloads from a URL.",
    ),
    Field(
        "defer_unseen_redraws",
        "Anki",
        "bool",
        "Skip redrawing Anki while it's out of sight",
        tooltip="While Anki is minimized or behind other windows, an app's change marks the deck "
        "list out of date instead of redrawing it. Applies immediately.",
    ),
)

RESTART_KEYS = frozenset(f.key for f in FIELDS if f.restart)

GATE_INFO: Dict[str, Tuple[str, str]] = {
    "anki_page_scripts": (
        "Allow card templates and add-on pages",
        (
            "Lets JavaScript in your cards and in other add-ons' pages inside Anki "
            "use the API. Leave off unless you use card templates or add-ons "
            "built for it: a shared deck could otherwise read, change or delete "
            "your collection while you review."
        ),
    ),
}
_UNKNOWN_GATE_TOOLTIP = "Opt-in switch - see the add-on documentation."


def _parse_cors(text: str) -> List[str]:
    out: List[str] = []
    for line in text.splitlines():
        origin = line.strip()
        if origin and origin not in out:
            out.append(origin)
    return out


_ORIGIN = re.compile(r"file://|[a-z][a-z0-9+.-]*://([\w.-]+|\[[0-9a-f:.]+\])(:\d{1,5})?", re.ASCII)


def clean_origin(line: str) -> str:
    """As a browser sends it in Origin, which is compared exactly."""
    # "null" is what sandboxed pages send.
    if line in ("*", "null"):
        return line
    scheme, sep, address = line.partition("://")
    host = re.split(r"[/?#]", address if sep else line, maxsplit=1)[0]
    if not sep:
        # Local addresses rarely have a certificate.
        name = host.rsplit(":", 1)[0]
        local = "." not in name or re.fullmatch(r"[\d.]+", name) or name.endswith(".local")
        scheme = "http" if local else "https"
    scheme = scheme.lower()
    if scheme in ("http", "https"):
        host = host.lower().removesuffix(":80" if scheme == "http" else ":443")
    return f"{scheme}://{host}"


def origin_problem(line: str) -> Optional[str]:
    origin = clean_origin(line)
    if origin in ("*", "null") or _ORIGIN.fullmatch(origin):
        return None
    return f"{line!r} is not a website address, such as 'https://app.asbplayer.dev'."


def form_values_from_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    for f in FIELDS:
        raw = cfg.get(f.key, DEFAULTS[f.key])
        if f.kind == "bool":
            values[f.key] = bool(raw)
        elif f.kind in ("int",):
            values[f.key] = int(raw)
        elif f.kind == "mib":
            values[f.key] = max(1, round(int(raw) / MIB))
        elif f.kind == "cors_list":
            values[f.key] = "\n".join(raw or [])
        else:
            values[f.key] = str(raw)
    values["gates"] = {
        k: bool(v) for k, v in {**DEFAULTS["gates"], **(cfg.get("gates") or {})}.items()
    }
    return values


def config_from_form(cfg: Dict[str, Any], values: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    baseline = form_values_from_config(cfg)
    new_cfg = dict(cfg)
    restart = False
    for f in FIELDS:
        if values[f.key] == baseline[f.key]:
            continue
        if f.kind == "mib":
            parsed: Any = int(values[f.key]) * MIB
        elif f.kind == "cors_list":
            parsed = _parse_cors(values[f.key])
            if f.key == "cors_allowlist":
                parsed = list(dict.fromkeys(map(clean_origin, parsed)))
            if parsed == list(cfg.get(f.key) or []):
                continue
        elif f.kind == "text":
            parsed = str(values[f.key]).strip()
            if parsed == baseline[f.key]:
                continue
        else:
            parsed = values[f.key]
        new_cfg[f.key] = parsed
        restart = restart or f.restart
    if values.get("gates", {}) != baseline["gates"]:
        new_cfg["gates"] = {k: bool(v) for k, v in values["gates"].items()}
    return new_cfg, restart


def validate_values(values: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    if not str(values.get("host", "")).strip():
        errors.append("Host must not be empty.")
    for name in _parse_cors(str(values.get("allowed_hosts", ""))):
        if not re.fullmatch(r"[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\]", name):
            errors.append(f"Other host names: {name!r} is not a host name (no http:// or port).")
    for f in FIELDS:
        if f.kind in ("int", "mib") and f.maximum > 0:
            v = values.get(f.key)
            if not isinstance(v, int) or not (f.minimum <= v <= f.maximum):
                errors.append(f"{f.label} must be between {f.minimum} and {f.maximum}.")
    return errors


def gate_rows(cfg: Dict[str, Any]) -> List[Tuple[str, str, str, bool]]:
    rows = []
    for key, value in sorted({**DEFAULTS["gates"], **(cfg.get("gates") or {})}.items()):
        label, tooltip = GATE_INFO.get(key, (key, _UNKNOWN_GATE_TOOLTIP))
        rows.append((key, label, tooltip, bool(value)))
    return rows


def _restart_server(mw: Any, *, enabled: bool) -> None:
    from aqt.utils import showWarning, tooltip

    from ..app import server_url, start_problem, start_server, stop_server_then

    def stopped(ok: bool) -> None:
        if not ok:
            showWarning(
                "The previous Tsunagi server thread is still shutting "
                "down, so its port may still be held. Restart Anki to "
                "apply the server settings."
            )
            return
        start_server(mw, announce_failure=False)
        problem = start_problem()
        url = server_url()
        if url:
            tooltip(f"Tsunagi server restarted on {url}")
        elif problem:
            showWarning(f"{problem['message']}\n\n{problem['advice']}")
        elif not enabled:
            tooltip("Tsunagi server stopped")

    stop_server_then(mw, stopped)


def _check_handover_port(cfg: Dict[str, Any]) -> None:
    from .config import _bindable

    if not cfg.get("enabled", True):
        return
    host = cfg.get("host", "127.0.0.1")
    port = int(cfg.get("port") or cfg.get("prefer_port") or 7777)
    if _bindable(host, port):
        return
    from ..app import server_url

    own = server_url()
    if own == f"http://{host}:{port}" or (host == "0.0.0.0" and own == f"http://127.0.0.1:{port}"):
        return
    raise ValueError(f"Port {port} is still in use. The AnkiConnect handover was cancelled.")


def save_settings(mw: Any, new_cfg: Dict[str, Any], *, disable_ankiconnect: bool = False) -> None:
    from .dialogs import (
        ANKICONNECT_ID,
        ankiconnect_import_record,
        ankiconnect_status,
        stop_ankiconnect_server,
    )

    if not disable_ankiconnect:
        apply_config(mw, new_cfg, write=True)
        return
    status = ankiconnect_status(mw.addonManager)
    if not status["installed"]:
        raise ValueError("AnkiConnect is no longer installed. Reopen settings and try again.")
    previous = dict(mw.addonManager.getConfig(ADDON_PACKAGE) or {})
    restore_server = None
    saving = False
    try:
        if status["enabled"]:
            mw.addonManager.toggleEnabled(ANKICONNECT_ID, enable=False)
        restore_server = stop_ankiconnect_server()
        _check_handover_port(new_cfg)
        new_cfg = {**new_cfg, **ankiconnect_import_record()}
        saving = True
        apply_config(mw, new_cfg, write=True)
    except Exception:
        try:
            if saving:
                apply_config(mw, previous, write=True)
        finally:
            try:
                if status["enabled"]:
                    mw.addonManager.toggleEnabled(ANKICONNECT_ID, enable=True)
            finally:
                if restore_server is not None:
                    restore_server()
        raise


def import_history_text(cfg: Dict[str, Any]) -> str:
    recorded = cfg.get("ankiconnect_imported_at")
    if recorded:
        try:
            local = datetime.fromisoformat(recorded).astimezone()
            return f"{local:%d %b %Y at %H:%M}"
        except (TypeError, ValueError, OverflowError):
            return "Unavailable"
    return "Not recorded"
