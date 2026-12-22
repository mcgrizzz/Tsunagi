from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Collection, Dict, FrozenSet, Optional

PUBLIC = "public"
ADDON = "addon"

_READ = (
    "notes",
    "cards",
    "decks",
    "deck_presets",
    "note_types",
    "tags",
    "reviews",
    "media",
    "collection",
    "addons",
)
_WRITE = ("notes", "cards", "decks", "deck_presets", "note_types", "tags", "reviews", "media")

PERMISSIONS = frozenset(
    {
        PUBLIC,
        *(f"read:{r}" for r in _READ),
        *(f"write:{r}" for r in _WRITE),
        "write",
        "gui",
        "sync",
        "manage",
        "memory_state",
        ADDON,
        "local_files",
        "events:changes",
        "events:reviews",
    }
)

GRANTS = (PERMISSIONS - {PUBLIC}) | {p.split(":", 1)[0] for p in PERMISSIONS - {PUBLIC}}

NO_ACCESS = "none"
BUILTIN_ROLES: Dict[str, Dict] = {
    "default": {
        "name": "Default",
        "grants": ["read", "write", "gui", "sync", "manage", "events:changes"],
    },
    "read_only": {"name": "Read-only", "grants": ["read", "events:changes"]},
    "everything": {
        "name": "Everything",
        "grants": sorted({p.split(":", 1)[0] for p in PERMISSIONS - {PUBLIC}}),
    },
    NO_ACCESS: {"name": "No access", "grants": []},
}


def is_grant(name: str) -> bool:
    return name in GRANTS or name.startswith(ADDON + ":")


class _Declaration(Dict[str, str]):
    because: Optional[str] = None


def requires(permission: str, *, because: Optional[str] = None) -> Dict[str, str]:
    if permission not in PERMISSIONS:
        raise ValueError(f"Unknown permission {permission!r}")
    extra = _Declaration({"x-permission": permission})
    extra.because = because
    return extra


def _implied(method: str, path: str) -> Optional[str]:
    if not path.startswith("/v1/"):
        return None
    resource = path.split("/")[2].split(":")[0].replace("-", "_")
    if resource == "gui":
        return "gui"
    reads = method == "GET" or (method == "POST" and path.endswith("/query"))
    name = f"{'read' if reads else 'write'}:{resource}"
    return name if name in PERMISSIONS else None


def declaration_problem(
    methods: Collection[str], path: str, extra: Optional[Dict[str, Any]]
) -> Optional[str]:
    route = f"{'/'.join(sorted(methods))} {path}"
    declared = (extra or {}).get("x-permission")
    if declared not in PERMISSIONS:
        return f"{route} declares no known permission. Add openapi_extra=requires(...)."
    because = getattr(extra, "because", None)
    implied = {_implied(method, path) for method in methods}
    if implied == {declared}:
        if because is None:
            return None
        return f"{route}: its path already implies {declared}. Remove the reason ({because!r})."
    if because and because.strip():
        return None
    names = " or ".join(sorted(name for name in implied if name))
    fix = f"Declare {names}, or explain" if names else "Explain"
    return (
        f"{route} declares {declared}, but its path implies {names or 'no known permission'}. "
        f"{fix} the choice with "
        f'requires("{declared}", because="..."). For create_resource_routes, change '
        "permission_resource or add permission_because."
    )


def only_reads(permission: Optional[str]) -> bool:
    return permission is not None and (permission == PUBLIC or permission.startswith("read:"))


def allows(grants: FrozenSet[str], permission: str) -> bool:
    return permission == PUBLIC or permission in grants or permission.split(":", 1)[0] in grants


@dataclass(frozen=True)
class Caller:
    name: str
    role: str
    role_name: str
    grants: FrozenSet[str]
    key: Optional[str]
    local: bool
    enabled: bool = True
    program: bool = False


current_caller: ContextVar[Optional[Caller]] = ContextVar("tsunagi_caller", default=None)

read_only: ContextVar[Optional[str]] = ContextVar("tsunagi_read_only", default=None)


def permitted(permission: str) -> bool:
    caller = current_caller.get()
    return caller is not None and allows(caller.grants, permission)


def current_denial(permission: str) -> str:
    caller = current_caller.get()
    return denied_message(caller, permission) if caller else f"needs {permission}"


def denied_message(caller: Caller, permission: str) -> str:
    if not caller.enabled:
        return f"{caller.name} is turned off; turn it on under Apps & keys in Tsunagi's settings"
    return (
        f"{caller.name} has the role {caller.role_name!r}, which does not "
        f"allow {permission}; change it in Tsunagi's settings"
    )


_DENIED = re.compile(
    r"( is turned off; turn it on under Apps & keys in"
    r"|, which does not allow (?P<permission>\S+); change it in) Tsunagi's settings$"
)


def denial_in(message: str) -> Optional[Dict[str, Any]]:
    """What a message ending in `denied_message` refused, or None for any other message."""
    found = _DENIED.search(message)
    if not found:
        return None
    permission = found["permission"]
    return {"refused": "role" if permission else "off", "permission": permission}
