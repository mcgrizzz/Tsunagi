import threading
from collections import deque
from typing import Any, Dict, List, Optional

from ..shared.compat_errors import API_KEY_ERROR
from ..shared.permissions import Caller, denial_in
from .settings import EXTENSION_ORIGINS, NO_KEY_LOCAL, NO_KEY_REMOTE

PER_CLIENT = 50
MAX_KEYLESS = 50
MAX_SHOWN = 200

_clients: Dict[str, Dict[str, Any]] = {}
_lock = threading.Lock()


def _client_of(entry: Dict[str, Any]) -> Dict[str, str]:
    app = entry.get("app")
    if app and app not in (NO_KEY_LOCAL, NO_KEY_REMOTE):
        return {"id": "app:" + app, "label": app, "kind": "app"}
    origin = entry.get("origin")
    if origin:
        extension = origin.startswith(EXTENSION_ORIGINS)
        return {
            "id": "origin:" + origin,
            "label": "Browser extension" if extension else origin,
            "kind": "extension" if extension else "website",
        }
    label = NO_KEY_LOCAL if entry.get("local") else NO_KEY_REMOTE
    return {"id": "nokey:" + label, "label": label, "kind": "no_key"}


def set_caller(entry: Dict[str, Any], caller: Caller, key: Any) -> None:
    entry.update(
        app=caller.name,
        app_off=not caller.enabled,
        role=caller.role,
        role_name=caller.role_name,
        unknown_key=bool(key) and caller.key is None,
    )


def set_error(entry: Dict[str, Any], message: str) -> None:
    entry.update(denial_in(message) or {})
    if message == API_KEY_ERROR:
        entry["refused"] = "key"
    entry["error"] = message[:200]


def result(entry: Dict[str, Any]) -> str:
    if entry.get("refused") or entry.get("status") in (401, 403):
        return "refused"
    return "error" if (entry.get("status") or 0) >= 400 or entry.get("error") else "ok"


def add(entry: Dict[str, Any]) -> None:
    who = _client_of(entry)
    entry["client"] = who["id"]
    with _lock:
        client = _clients.pop(who["id"], None)
        if client is None:
            client = {
                **who,
                "entries": deque(maxlen=PER_CLIENT),
                "requests": 0,
                "failed": 0,
                "first": entry.get("time"),
            }
            if who["kind"] != "app":
                keyless = [cid for cid, c in _clients.items() if c["kind"] != "app"]
                for cid in keyless[: max(0, len(keyless) - MAX_KEYLESS + 1)]:
                    del _clients[cid]
        _clients[who["id"]] = client
        client["entries"].append(entry)
        client["requests"] += 1
        client["failed"] += result(entry) != "ok"
        client["last"] = entry.get("time")


def clients() -> List[Dict[str, Any]]:
    with _lock:
        return [{k: v for k, v in c.items() if k != "entries"} for c in reversed(_clients.values())]


def last() -> Optional[Dict[str, Any]]:
    with _lock:
        if not _clients:
            return None
        client = next(reversed(_clients.values()))
        entry = client["entries"][-1]
    return {
        "label": client["label"],
        "kind": client["kind"],
        "local": bool(entry.get("local")),
        "time": entry.get("time"),
        "refused": result(entry) == "refused",
    }


def recent(
    client: Optional[str] = None, failed_only: bool = False, text: str = ""
) -> List[Dict[str, Any]]:
    from .request_reasons import explain

    with _lock:
        pools = (
            [_clients[client]] if client in _clients else [] if client else list(_clients.values())
        )
        entries = [e for c in pools for e in c["entries"]]
    needle = text.strip().lower()
    out = []
    for e in sorted(entries, key=lambda e: e.get("time") or 0, reverse=True):
        if failed_only and result(e) == "ok":
            continue
        e = {**e, "result": result(e), "reason": explain(e)}
        if (
            needle
            and needle
            not in " ".join(
                str(e.get(k) or "")
                for k in ("method", "path", "action", "origin", "app", "error", "reason", "status")
            ).lower()
        ):
            continue
        out.append(e)
        if len(out) == MAX_SHOWN:
            break
    return out


def clear() -> None:
    with _lock:
        _clients.clear()
