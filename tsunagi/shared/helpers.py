from typing import Any, Dict, List, Sequence, Type, TypeVar

from pydantic import BaseModel

from .errors import ConflictError
from .errors import ValidationError as TsunagiValidationError

T = TypeVar("T", bound=BaseModel)


def normalize_field_names(data: Dict[str, Any], schema: Type[T]) -> Dict[str, Any]:
    validated = schema.parse_obj(data)

    return validated.dict(by_alias=True, exclude_none=True)


def validate_required_keys(data: Dict[str, Any], keys: Sequence[str]) -> None:
    for key in keys:
        if key not in data or data[key] is None:
            raise TsunagiValidationError(f"'{key}' is required")


def copy_if_present(source: Dict[str, Any], target: Dict[str, Any], keys: Sequence[str]) -> None:
    for key in keys:
        if key in source:
            target[key] = source[key]


def validate_nonempty_list(data: Dict[str, Any], key: str, item_name: str = "item") -> List[Any]:
    value = data.get(key, [])
    if not value or not isinstance(value, list) or len(value) == 0:
        raise TsunagiValidationError(f"At least one {item_name} is required in '{key}'")
    return value


def find_in_subresource(
    parent: Dict[str, Any],
    json_key: str,
    identifier_value: Any,
    identifier_field: str = "name",
) -> Dict[str, Any]:
    items = parent.get(json_key, [])

    for item in items:
        if item.get(identifier_field) == identifier_value:
            return item

    available = [item.get(identifier_field) for item in items]
    raise TsunagiValidationError(
        f"Item with {identifier_field}='{identifier_value}' not found in {json_key}. "
        f"Available: {', '.join(str(v) for v in available)}"
    )


def validate_subresource_order(
    parent: Dict[str, Any],
    json_key: str,
    order: List[Any],
    identifier_field: str = "name",
) -> None:
    items = parent.get(json_key, [])
    existing = {item[identifier_field] for item in items}
    order_set = set(order)

    if len(order_set) != len(order):
        raise TsunagiValidationError("Duplicate items in order array")

    missing = existing - order_set
    extra = order_set - existing

    if missing or extra:
        errors = []
        if missing:
            errors.append(f"Missing from order: {missing}")
        if extra:
            errors.append(f"Not in {json_key}: {extra}")
        raise TsunagiValidationError(". ".join(errors))


def ensure_name_free(kind: str, name: Any, others: Any) -> None:
    """
    Anki keeps deck, note type, field, template and preset names unique ignoring case, and on a
    clash renames silently (`Front+`, `Basic-93af0`) or keeps both (presets).
    """
    folded = str(name).casefold()
    if any(str(other).casefold() == folded for other in others):
        raise ConflictError(f"{kind} name '{name}' already exists")


def parse_include(text: Any, allowed: Sequence[str]) -> set:
    from fastapi.exceptions import RequestValidationError

    parts = {p.strip() for p in str(text or "").split(",") if p.strip()}
    unknown = sorted(parts - set(allowed))
    if unknown:
        raise RequestValidationError(
            [
                {
                    "loc": ("query", "include"),
                    "type": "value_error",
                    "msg": f"unknown part {unknown[0]!r}; include takes: {', '.join(allowed)}",
                }
            ]
        )
    return parts
