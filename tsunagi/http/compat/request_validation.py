"""The pinned AnkiConnect HTTP request schema; native routes do not use it."""

import re
from pprint import pformat
from textwrap import indent
from typing import Any, Optional

REQUEST_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "minLength": 1},
        "version": {"type": "integer"},
        "params": {"type": "object"},
    },
    "required": ["action"],
}


def legacy_envelope(body: Any) -> Any:
    """AnkiConnect's envelope normalization (plugin/legacy.py legacy_request).

    For the request and each multi entry alike: a null version is 4, a
    decimal string or a whole number its integer, and null or [] params are
    {}. Raises ValueError, with AnkiConnect's message, for any other version
    or params, or a request that isn't an object.
    """
    if not isinstance(body, dict):
        raise ValueError("Legacy requests must be objects.")
    body = dict(body)
    version = body.get("version")
    if version is None:
        version = 4
    elif isinstance(version, str) and re.fullmatch(r"[+-]?[0-9]{1,19}", version.strip()):
        version = int(version)
    elif type(version) is float and version.is_integer() and abs(version) <= 9007199254740991:
        version = int(version)
    if type(version) is not int:
        raise ValueError("version must be an integer.")
    body["version"] = version
    params = body.get("params")
    if params is None or params == []:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("params must be an object.")
    body["params"] = params
    return body


def _error(message: str, validator: str, value: Any, field: Optional[str] = None) -> str:
    schema = REQUEST_SCHEMA if field is None else REQUEST_SCHEMA["properties"][field]
    schema_path = "" if field is None else f"['properties'][{field!r}]"
    instance_path = "" if field is None else f"[{field!r}]"
    schema_text = indent(pformat(schema, width=72, sort_dicts=False), "    ")
    instance_text = indent(pformat(value, width=72, sort_dicts=False), "    ")
    return (
        f"{message}\n\nFailed validating {validator!r} in schema{schema_path}:\n"
        f"{schema_text}\n\nOn instance{instance_path}:\n{instance_text}"
    )


def request_error(body: dict) -> Optional[str]:
    """Validate this fixed shallow schema, with jsonschema 4.23 diagnostics.

    Runs after legacy_envelope, so only the action can still be wrong.
    Upstream validates only the outer HTTP request. Its multi entries bypass this
    schema. Keep the rules explicit here rather than adding a general validator
    and its dependencies to the installed addon.
    """
    if "action" not in body:
        return _error("'action' is a required property", "required", body)
    value = body["action"]
    if not isinstance(value, str):
        return _error(f"{value!r} is not of type 'string'", "type", value, "action")
    if not value:
        return _error("'' should be non-empty", "minLength", value, "action")
    return None
