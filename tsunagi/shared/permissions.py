"""
Permissions, roles and the caller of the current request (backlog 6.5a).

Every route declares one permission with `openapi_extra=requires(...)`,
which also publishes it in the OpenAPI document as `x-permission`. Without a
reason, one that differs from what the path implies stops the app from loading
(declaration_problem). Every AnkiConnect action declares one in
`registry.register(..., permission=...)`.
Each app (and each of the two "No key" rows) has one role, and a role
grants whole areas ("write") or single names ("write:notes").
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Collection, Dict, FrozenSet, Optional

PUBLIC = "public"  # reachable by anyone who can reach the server
# One add-on item (`addon:<provider>/<item>`, 2b-P). As a route's declaration
# it means the handler checks the item; as a grant, every approved item.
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
        "write",  # routes that can change anything (undo)
        "gui",
        "sync",
        "manage",
        "memory_state",
        ADDON,
        # Checked inside handlers or the event stream, not declared by a route.
        "local_files",
        "events:changes",
        "events:reviews",
    }
)

# What a role may list: any permission, or a whole area. Roles may also list
# `addon:<provider>/<item>` names, which come from the providers (is_grant).
GRANTS = (PERMISSIONS - {PUBLIC}) | {p.split(":", 1)[0] for p in PERMISSIONS - {PUBLIC}}

NO_ACCESS = "none"
BUILTIN_ROLES: Dict[str, Dict] = {
    # Everything any AnkiConnect client can do, so swapping it in just works.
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
    """openapi_extra whose reason stays out of the published document."""

    because: Optional[str] = None


def requires(permission: str, *, because: Optional[str] = None) -> Dict[str, str]:
    """openapi_extra for a route that needs `permission`; `because` says why it
    isn't the one its path implies."""
    if permission not in PERMISSIONS:
        raise ValueError(f"Unknown permission {permission!r}")
    extra = _Declaration({"x-permission": permission})
    extra.because = because
    return extra


def _implied(method: str, path: str) -> Optional[str]:
    """`GET /v1/note-types/{id}` implies read:note_types; `/query` reads too."""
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
    """What to fix when a route's permission doesn't fit its path, else None."""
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
    """A grant covers its own name and, for an area, every name in it."""
    return permission == PUBLIC or permission in grants or permission.split(":", 1)[0] in grants


@dataclass(frozen=True)
class Caller:
    """Who sent a request: an app, or one of the two "No key" rows."""

    name: str
    role: str
    role_name: str
    grants: FrozenSet[str]
    key: Optional[str]  # to resolve the same caller again (event streams)
    local: bool
    enabled: bool = True  # False: an app turned off in settings, granted nothing
    program: bool = False  # a program on this computer, not a browser (local_files)


# Set for each request by the auth middleware, and per action by the
# AnkiConnect dispatcher. Unset means no request: nothing is permitted.
current_caller: ContextVar[Optional[Caller]] = ContextVar("tsunagi_caller", default=None)

# Names the current route or action when it declares a read or `public`, and so may not
# start a collection write (adapters/ops.py). None allows writes.
read_only: ContextVar[Optional[str]] = ContextVar("tsunagi_read_only", default=None)


def permitted(permission: str) -> bool:
    """Whether the current request's caller has `permission`."""
    caller = current_caller.get()
    return caller is not None and allows(caller.grants, permission)


def current_denial(permission: str) -> str:
    """Why the current caller lacks `permission` (for handler-level checks)."""
    caller = current_caller.get()
    return denied_message(caller, permission) if caller else f"needs {permission}"


def denied_message(caller: Caller, permission: str) -> str:
    if not caller.enabled:
        return f"{caller.name} is turned off; turn it on under Apps & keys in Tsunagi's settings"
    return (
        f"{caller.name} has the role {caller.role_name!r}, which does not "
        f"allow {permission}; change it in Tsunagi's settings"
    )
