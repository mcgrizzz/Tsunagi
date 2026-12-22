from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from ..shared.permissions import BUILTIN_ROLES, NO_ACCESS

TIMEOUT = 130.0


@dataclass(frozen=True)
class AccessAsk:
    origin: Optional[str]
    name: str
    address: Optional[str]
    existing: Optional[Tuple[str, str, bool]]
    roles: List[Tuple[str, str]]
    access: Dict[str, str]
    role: str


@dataclass
class AccessDecision:
    accepted: bool = False
    role: Optional[str] = None
    ignore: bool = False

    def __bool__(self) -> bool:
        return self.accepted


@dataclass
class _Pending:
    done: threading.Event = field(default_factory=threading.Event)
    answer: Dict[str, Any] = field(default_factory=lambda: {"permission": "denied"})


_lock = threading.Lock()
_pending: Dict[str, _Pending] = {}


def _roles(settings: Any) -> List[Tuple[str, str]]:
    ids = list(BUILTIN_ROLES) + [r for r in (settings.get("roles") or {}) if r not in BUILTIN_ROLES]
    return [(rid, settings.role(rid)[0]) for rid in ids if rid != NO_ACCESS]


def _suggested_role(roles: List[Tuple[str, str]], wanted: Optional[str]) -> str:
    if wanted:
        for rid, name in roles:
            if wanted in (rid, name) or wanted.casefold() == name.casefold():
                return rid
    return "default"


def _app_name(origin: Optional[str], name: Optional[str], address: Optional[str]) -> str:
    if name and name.strip():
        return name.strip()
    if origin:
        return urlsplit(origin).netloc or origin
    return f"Program on {address}" if address else "Program on this computer"


def _existing(apps: List[Dict[str, Any]], origin: Optional[str], name: str) -> Optional[int]:
    for i, app in enumerate(apps):
        if origin and app.get("origin") == origin:
            return i
        if not origin and not app.get("origin") and app.get("name") == name:
            return i
    return None


def _free_name(apps: List[Dict[str, Any]], name: str, skip: Optional[int]) -> str:
    taken = {a.get("name") for i, a in enumerate(apps) if i != skip}
    candidate, n = name, 2
    while candidate in taken:
        candidate, n = f"{name} ({n})", n + 1
    return candidate


def request_access(
    settings: Any,
    ask: Callable[[AccessAsk], AccessDecision],
    *,
    origin: Optional[str],
    local: bool,
    address: Optional[str],
    name: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    if settings.is_blocked_anki_page(origin):
        return {"permission": "denied"}
    if origin:
        if origin in (settings.get("ankiconnect_ignore_origins") or []):
            return {"permission": "denied"}
    app_name = _app_name(origin, name, None if local else address)
    if not origin and app_name in (settings.get("ignored_programs") or []):
        return {"permission": "denied"}

    requester = origin or f"program:{app_name}"
    with _lock:
        pending = _pending.get(requester)
        first = pending is None
        if first:
            pending = _pending[requester] = _Pending()
    if not first:
        pending.done.wait(TIMEOUT)
        return dict(pending.answer)
    try:
        pending.answer = _ask_and_apply(settings, ask, origin, local, address, app_name, role)
        return dict(pending.answer)
    finally:
        pending.done.set()
        with _lock:
            _pending.pop(requester, None)


def _ask_and_apply(
    settings: Any,
    ask: Callable[[AccessAsk], AccessDecision],
    origin: Optional[str],
    local: bool,
    address: Optional[str],
    app_name: str,
    role: Optional[str],
) -> Dict[str, Any]:
    from .settings_page import role_sentence

    apps = [dict(a) for a in settings.get("apps") or [] if isinstance(a, dict)]
    roles = _roles(settings)
    found = _existing(apps, origin, app_name)
    existing = None
    if found is not None:
        existing = (
            str(apps[found].get("name")),
            settings.role(apps[found].get("role"))[0],
            apps[found].get("enabled") is not False,
        )
    decision = ask(
        AccessAsk(
            origin=origin,
            name=app_name,
            address=None if local else address,
            existing=existing,
            roles=roles,
            access={
                rid: role_sentence(settings.role(rid)[1], settings.addon_enabled())
                for rid, _ in roles
            },
            role=_suggested_role(roles, role),
        )
    )
    if not decision:
        if decision.ignore:
            if origin:
                settings.update(
                    ankiconnect_ignore_origins=[
                        *settings.get("ankiconnect_ignore_origins", []),
                        origin,
                    ]
                )
            else:
                settings.update(ignored_programs=[*settings.get("ignored_programs", []), app_name])
        return {"permission": "denied"}

    chosen = decision.role if decision.role in {rid for rid, _ in roles} else "default"
    key = secrets.token_urlsafe(24)
    apps = [dict(a) for a in settings.get("apps") or [] if isinstance(a, dict)]
    found = _existing(apps, origin, app_name)
    if found is None:
        app = {"name": _free_name(apps, app_name, None), "key": key, "role": chosen}
        if origin:
            app["origin"] = origin
        apps.append(app)
    else:
        app = apps[found]
        app.update(key=key, role=chosen)
        app.pop("enabled", None)
    settings.update(apps=apps)
    return {
        "permission": "granted",
        "key": key,
        "app": app["name"],
        "role": settings.role(chosen)[0],
    }
