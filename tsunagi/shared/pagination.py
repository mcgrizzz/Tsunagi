import base64
import hashlib
import json
from typing import Any, Callable, Iterable, List, Optional, Tuple, TypeVar

T = TypeVar("T")

# The open collection, set by the app (tsunagi/app.py). A cursor names it, so
# one from another profile is refused instead of paging that collection (6.120).
collection: Callable[[], str] = lambda: ""


def _tag() -> str:
    return hashlib.sha256(collection().encode("utf-8")).hexdigest()[:12]


def _b64u_encode(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode("utf-8")).decode(
        "ascii"
    )


def _b64u_decode(s: str) -> dict:
    return json.loads(
        base64.b64decode(s.encode("ascii"), altchars=b"-_", validate=True).decode("utf-8")
    )


def _decode(cursor: Any) -> dict:
    """The cursor's state, once it's known to be this collection's."""
    try:
        if not isinstance(cursor, str) or not cursor:
            raise ValueError
        state = _b64u_decode(cursor)
        if not isinstance(state, dict) or not isinstance(state.get("c"), str):
            raise ValueError
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(
            "Invalid pagination cursor. Use next_cursor from the previous response, or omit cursor to start over."
        ) from exc
    if state.pop("c") != _tag():
        raise ValueError(
            "This cursor is from another profile's collection. Omit cursor to start over."
        )
    return state


def decode_cursor(cursor: Optional[str], *, key_type: type = int) -> dict:
    """Decode an opaque continuation token, rejecting malformed state."""
    if cursor is None:
        return {}
    state = _decode(cursor)
    try:
        if set(state) != {"last_key"}:
            raise ValueError
        key = state["last_key"]
        # bool is an int subclass, but never a valid resource ID.
        if type(key) is not key_type:
            raise ValueError
        if key_type is int and not 0 <= key <= 2**63 - 1:
            raise ValueError
        if key_type is str and not key:
            raise ValueError
        return state
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(
            "Invalid pagination cursor. Use next_cursor from the previous response, or omit cursor to start over."
        ) from exc


def encode_cursor(state: dict) -> str:
    return _b64u_encode({**state, "c": _tag()})


def decode_keyset_cursor(cursor: Optional[str]) -> Optional[Tuple[Any, int]]:
    """A column-ordered query's cursor (backlog 8.1b): the last row's value and id."""
    if cursor is None:
        return None
    state = _decode(cursor)
    try:
        if set(state) != {"after"}:
            raise ValueError
        value, last = state["after"]
        if type(value) not in (int, str) or type(last) is not int:
            raise ValueError
        return value, last
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(
            "Invalid pagination cursor. Use next_cursor from the previous response, or omit cursor to start over."
        ) from exc


def decode_order_cursor(cursor: Optional[str]) -> dict:
    """An ordered query's cursor: the position after the last row, and that row's id."""
    if cursor is None:
        return {}
    state = _decode(cursor)
    try:
        if (
            set(state) != {"pos", "last"}
            or type(state["pos"]) is not int
            or state["pos"] < 0
            or type(state["last"]) not in (int, str)
        ):
            raise ValueError
        return state
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError(
            "Invalid pagination cursor. Use next_cursor from the previous response, or omit cursor to start over."
        ) from exc


def paginate_keyset(
    items: Iterable[T],
    limit: Optional[int],
    cursor: Optional[str],
    key_fn: Callable[[T], Any],
    key_type: type = int,
) -> Tuple[List[T], Optional[str]]:
    state = decode_cursor(cursor, key_type=key_type)
    last_key = state.get("last_key")

    lim = max(1, int(limit)) if limit is not None else None
    out: List[T] = []
    page_last: Optional[Any] = None
    more = False

    for it in items:
        k = key_fn(it)
        if last_key is not None and k <= last_key:
            continue
        if lim is None or len(out) < lim:
            out.append(it)
            page_last = k
        else:
            more = True
            break

    next_cursor = encode_cursor({"last_key": page_last}) if more else None
    return out, next_cursor
