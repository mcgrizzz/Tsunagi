from __future__ import annotations

from typing import Any, Dict, Optional

from ..shared.compat_errors import UNSUPPORTED_ACTION
from .settings_page import PERMISSION_TEXTS

_CANT = {
    "write": "change everything in your collection, which this needs",
    "gui": "open Anki's windows",
    "sync": "sync",
    "manage": "import, export, check the database, switch profile or close Anki",
    "local_files": "use your files",
    "memory_state": "overwrite FSRS memory",
    "events:changes": "get live updates",
    "events:reviews": "follow each card you answer",
}
_VERBS = {"read": "see", "write": "change"}


def _cant(permission: str) -> str:
    if permission in _CANT:
        return _CANT[permission]
    text = PERMISSION_TEXTS.get(permission)
    if text is None:
        return "run this add-on action"
    return f"{_VERBS[permission.split(':')[0]]} {text.noun}"


def _refusal(entry: Dict[str, Any]) -> Optional[str]:
    why = entry.get("refused")
    if why == "off" or (why == "site_key" and entry.get("app_off")):
        return f"{entry['app']} is turned off."
    if why == "role":
        return (
            f"{entry['app']} has the role {entry['role_name']}, "
            f"which can't {_cant(entry['permission'])}."
        )
    if why == "key":
        if entry.get("unknown_key"):
            return "It sent a key that no app has."
        return "It sent no key, and it needs one."
    if why == "site":
        return "This website isn't allowed."
    if why == "site_scheme":
        return f"This website uses {entry['uses']}://, but your list has {entry['listed']}."
    if why == "anki_page":
        return "Anki's own pages aren't allowed."
    if why == "site_key":
        return "This website has its own key, but didn't send it."
    if why == "host":
        return f"It used the address {entry['host']}, which isn't allowed."
    if why == "asked":
        return "It asked for access and wasn't allowed."
    return None


def explain(entry: Dict[str, Any]) -> Optional[str]:
    said = _refusal(entry) or entry.get("error")
    if said == UNSUPPORTED_ACTION:
        said = "AnkiConnect has no action with this name."
    batch = entry.get("batch")
    if not batch or not said:
        return said
    failed, total, action = batch
    return f"{failed} of {total} actions failed. {action}: {said}"
