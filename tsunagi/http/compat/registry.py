"""
Action registry for AnkiConnect compatibility layer.

Maps AnkiConnect action names to handler functions. Handlers either take the
raw params dict, or - when registered with a pydantic params model - the
validated model instance.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple, Type

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from ...shared.permissions import PERMISSIONS

ActionHandler = Callable[[Any], Any]


class AnkiConnectRegistry:
    def __init__(self):
        self._handlers: Dict[str, Tuple[ActionHandler, Optional[Type[BaseModel]]]] = {}
        self._permissions: Dict[str, str] = {}

    def register(
        self,
        action_name: str,
        params: Optional[Type[BaseModel]] = None,
        *,
        permission: str,
    ) -> Callable[[ActionHandler], ActionHandler]:
        if permission not in PERMISSIONS:
            raise ValueError(f"Unknown permission {permission!r} for '{action_name}'")

        def decorator(func: ActionHandler) -> ActionHandler:
            if action_name in self._handlers:
                raise ValueError(f"Action '{action_name}' is already registered")
            self._handlers[action_name] = (func, params)
            self._permissions[action_name] = permission
            return func

        return decorator

    def handle(self, action_name: str, params: Optional[Dict[str, Any]] = None) -> Any:
        if action_name not in self._handlers:
            from ...shared.compat_errors import UNSUPPORTED_ACTION

            raise ValueError(UNSUPPORTED_ACTION)

        handler, model = self._handlers[action_name]
        if model is not None:
            try:
                parsed = model.parse_obj(params or {})
            except PydanticValidationError as e:
                raise ValueError(str(e)) from e
            return handler(parsed)
        return handler(params or {})

    def is_registered(self, action_name: str) -> bool:
        return action_name in self._handlers

    def permission_of(self, action_name: str) -> str:
        """The permission a registered action declared."""
        return self._permissions[action_name]

    def list_actions(self) -> list[str]:
        return sorted(self._handlers.keys())


registry = AnkiConnectRegistry()
