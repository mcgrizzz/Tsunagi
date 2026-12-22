from typing import Any

_WORDS = {"true": True, "false": False, "1": True, "0": False}


def on_or_off(value: Any, label: str, *, null: bool = False) -> bool:
    """AnkiConnect's rule for an on/off option. `null` is what a null means."""
    if value is None:
        return null
    if isinstance(value, str):
        value = _WORDS.get(value.strip().lower(), value)
    if type(value) is int and value in (0, 1):
        value = bool(value)
    if not isinstance(value, bool):
        raise ValueError(f"{label} must be boolean")
    return value
