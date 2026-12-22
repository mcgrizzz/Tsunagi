"""
Wire semantics verified against AnkiConnect's source:
- `version` defaults to 4. Success replies are BARE results for version <= 4
  and {"result": ..., "error": null} envelopes for >= 5.
- Error replies are ALWAYS {"result": null, "error": "<msg>"} regardless of
  version.
- `multi` re-dispatches each entry of params["actions"] as a full raw request
  (own version default 4, own key check); one failure doesn't abort the rest;
  nested multi is allowed. The list is wrapped per the OUTER version.
- requestPermission is exempt from the key gate but its result is still
  version-formatted.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

from ...adapters import request_log
from ...adapters.dialogs import PermissionDecision
from ...adapters.settings import from_program
from ...shared.compat_errors import (
    ACTION_FAILED,
    API_KEY_ERROR,
    UNSUPPORTED_ACTION,
)
from ...shared.errors import ValidationError as TsunagiValidationError
from ...shared.permissions import allows, current_caller, denied_message, only_reads, read_only
from .registry import registry
from .request_validation import legacy_envelope

_ACTIONS_CACHE = None
_HTTP_PERMISSION = object()


def _success(version: Any, result: Any) -> Any:
    try:
        return result if version <= 4 else {"result": result, "error": None}
    except TypeError as exc:
        return _error(str(exc))


def _error(message: str) -> Dict[str, Any]:
    return {"result": None, "error": message}


def _default_settings():
    from ...adapters.settings import settings

    return settings


def _default_ask(origin: Any) -> PermissionDecision:
    from ...adapters.dialogs import ask_permission_dialog
    from ...adapters.settings import settings
    from ...adapters.settings_page import role_sentence

    role, grants = settings.role(settings.get("no_key_local_role"))
    return ask_permission_dialog(origin, role, role_sentence(grants, settings.addon_enabled()))


def request_permission(
    origin: Any,
    settings: Any,
    ask: Optional[Callable[[Any], bool | PermissionDecision]],
    *,
    allowed: Any = _HTTP_PERMISSION,
    local: bool = True,
) -> Dict[str, Any]:
    granted = {
        "permission": "granted",
        # Canonical spells this with a lowercase k ("requireApikey"); clients
        # read that exact key, so don't "fix" the casing.
        "requireApikey": not settings.resolve_caller(None, local).grants,
        "version": 6,
    }
    if allowed is _HTTP_PERMISSION:
        allowed = origin is None or settings.is_origin_allowed(origin)
    if allowed:
        return granted
    blocked = getattr(settings, "is_blocked_anki_page", None)
    if blocked is not None and blocked(origin):
        return {"permission": "denied"}
    if origin in settings.get("ankiconnect_ignore_origins", []):
        return {"permission": "denied"}
    ask = ask or _default_ask
    decision = ask(origin)
    if decision:
        # Nested permission calls can explicitly force a prompt for an already
        # allowed origin. Upstream appends every acceptance, including duplicates
        # and non-string child values; keep that behavior in the shim.
        settings.update(cors_allowlist=[*settings.get("cors_allowlist", []), origin])
        return granted
    if origin and isinstance(decision, PermissionDecision) and decision.ignore:
        settings.update(
            ankiconnect_ignore_origins=[
                *settings.get("ankiconnect_ignore_origins", []),
                origin,
            ]
        )
    return {"permission": "denied"}


def handle_ankiconnect_rpc(
    raw: Dict[str, Any],
    origin: Optional[str] = None,
    settings: Any = None,
    ask_permission: Optional[Callable[[Any], bool | PermissionDecision]] = None,
    *,
    _nested: bool = False,
    local: bool = True,
) -> Any:
    if isinstance(raw, dict):
        try:
            raw = legacy_envelope(raw)
        except ValueError as e:
            return _error(str(e))
    action = raw.get("action", "")
    version = raw.get("version", 4)
    params = raw.get("params", {})
    key = raw.get("key")
    settings = settings if settings is not None else _default_settings()

    if action == "requestPermission":
        from .signatures import validate_arguments

        try:
            # Upstream's HTTP wrapper supplies these two arguments from the
            # Origin gate only for the outer request. Multi children bind their
            # own arguments without another pass through the HTTP wrapper.
            if not _nested and isinstance(params, dict):
                validate_arguments(action, {**params, "origin": origin, "allowed": True})
            else:
                validate_arguments(action, params)
            if _nested:
                return _success(
                    version,
                    request_permission(
                        params["origin"],
                        settings,
                        ask_permission,
                        allowed=params["allowed"],
                        local=local,
                    ),
                )
            return _success(
                version, request_permission(origin, settings, ask_permission, local=local)
            )
        except ValueError as e:
            return _error(str(e))

    caller = settings.resolve_caller(key, local, from_program(origin))
    if caller.key is None and not caller.grants:
        return _error(API_KEY_ERROR)

    if not isinstance(action, str):
        return _error(UNSUPPORTED_ACTION)
    if action != "multi" and not registry.is_registered(action):
        return _error(UNSUPPORTED_ACTION)
    if action != "multi":
        permission = registry.permission_of(action)
        if not allows(caller.grants, permission):
            return _error(denied_message(caller, permission))

    from .signatures import validate_arguments

    try:
        validate_arguments(action, params)
    except ValueError as e:
        return _error(str(e))

    if action == "multi":
        try:
            subs = [
                handle_ankiconnect_rpc(
                    sub,
                    origin=origin,
                    settings=settings,
                    ask_permission=ask_permission,
                    _nested=True,
                    local=local,
                )
                for sub in params["actions"]
            ]
        except (TypeError, AttributeError) as exc:
            return _error(str(exc))
        return _success(version, subs)

    token = current_caller.set(caller)
    permission = registry.permission_of(action)
    read_only_token = read_only.set(
        f"AnkiConnect action {action} ({permission})" if only_reads(permission) else None
    )
    try:
        return _success(version, registry.handle(action, params))
    except (ValueError, TsunagiValidationError) as e:
        return _error(str(e))
    except Exception:
        logging.getLogger(__name__).exception("AnkiConnect action failed")
        return _error(ACTION_FAILED)
    finally:
        read_only.reset(read_only_token)
        current_caller.reset(token)


def _failure(reply: Any) -> Optional[str]:
    error = reply.get("error") if isinstance(reply, dict) else None
    return error if isinstance(error, str) else None


def log_reply(entry: Dict[str, Any], body: Dict[str, Any], reply: Any) -> None:
    """AnkiConnect answers errors with 200, and a `multi` hides its actions' errors in its result."""
    error = _failure(reply)
    result = reply["result"] if isinstance(reply, dict) and "result" in reply else reply
    if error is None and body["action"] == "multi":
        replies = zip(body["params"]["actions"], map(_failure, result), strict=False)
        failures = [(sub.get("action"), failure) for sub, failure in replies if failure is not None]
        if failures:
            action, error = failures[0]
            entry["batch"] = (len(failures), len(result), str(action)[:100])
    if error is not None:
        request_log.set_error(entry, error)
    elif body["action"] == "requestPermission" and result["permission"] == "denied":
        entry["refused"] = "asked"


def origin_allowed_for(
    action: str, origin: Optional[str], settings: Any = None, key: Any = None
) -> bool:
    """
    AnkiConnect's rule: a request with no Origin (non-browser client) is fine,
    an allowlisted origin is fine, and requestPermission is always let through
    so a browser client can ask for access.
    """
    if origin is None:
        return True
    if action == "requestPermission":
        return True
    settings = settings if settings is not None else _default_settings()
    return settings.origin_allowed_with(origin, key)


def get_available_actions() -> Dict[str, list[str]]:
    global _ACTIONS_CACHE
    if _ACTIONS_CACHE is None:
        _ACTIONS_CACHE = sorted(registry.list_actions() + ["multi", "requestPermission"])
    return {"actions": _ACTIONS_CACHE}
