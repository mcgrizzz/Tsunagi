"""
In-memory event broker feeding the SSE stream at GET /v1/events.

Cross-request state in the jobs.py/settings.py shape: a module singleton
guarded by a lock, written from the Qt main thread (gui_hooks callbacks in
the root __init__.py) and drained from the server's asyncio loop. Pure
stdlib - protobuf OpChanges objects arrive duck-typed, so this module stays
importable headless.

Delivery is best-effort and live-only: each subscriber has a bounded queue,
and a consumer that falls behind gets a `gap` replacing its incomplete
backlog on the next drain. Collection notifications describe each affected
resource with a named event, before subscriber filtering and queueing.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, FrozenSet, List, Optional
from uuid import uuid4

from ..shared.permissions import allows, current_caller

MAX_QUEUED = 500  # per subscriber; beyond this the oldest events drop


CHANGE_RESOURCES = frozenset(
    {
        "notes",
        "cards",
        "note_types",
        "decks",
        "tags",
        "reviews",
        "scheduler",
        "config",
    }
)
DATA_EVENT_TYPES = (
    frozenset(f"{resource}.stale" for resource in CHANGE_RESOURCES)
    | frozenset(
        f"{resource}.{kind}"
        for resource in ("notes", "cards")
        for kind in ("created", "updated", "deleted")
    )
    | {"reviews.created", "decks.counts"}
)
# access.changed is a connection message, like ready and gap: every stream
# gets it, and types=access.changed asks for nothing else (6.100).
ACCESS_CHANGED = "access.changed"
# Anki's day changed (R22): searches like is:due now match other rows, with
# no row written. Part of `change`, about no one resource.
DAY_CHANGED = "day.changed"
EVENT_TYPES = DATA_EVENT_TYPES | {"change", "cards.answered", "sync", ACCESS_CHANGED, DAY_CHANGED}
# Events add-on providers declare (addon_actions): addons.<provider>.<event>.
# resources=addons selects them all; they aren't part of `change`.
ADDONS = "addons"
ADDON_EVENT_PREFIX = ADDONS + "."


def _collection_events(payload: dict, *, broad: bool = False) -> List[dict]:
    """Describe each resource once, using confirmed results where available."""
    affected = payload.get("affected")
    resources = (
        CHANGE_RESOURCES if broad or not affected or "collection" in affected else set(affected)
    )
    results = {} if broad else payload.get("changes", {})
    metadata = {key: payload[key] for key in ("by", "app", "anki") if key in payload}
    events = []
    for resource in sorted(resources | results.keys()):
        if resource in results:
            for kind, ids in results[resource].items():
                if ids:
                    events.append({**metadata, "type": f"{resource}.{kind}", "ids": ids})
        else:
            events.append(
                {
                    **metadata,
                    "type": f"{resource}.stale",
                    "reason": "collection" if broad else "details_unavailable",
                }
            )
    return events


class ApiOp:
    """
    Passed as CollectionOp's `initiator` for every Tsunagi mutation. Anki
    delivers it verbatim to operation_did_execute as `handler`, which makes
    it two things at once: the origin marker ("api") and the carrier for the
    per-op identity (note ids etc.) that OpChanges structurally lacks -
    riding through Anki itself, so there is no correlation race between
    concurrent ops. After a dev reload an in-flight op still holding the old
    module's class maps to origin "ui" - harmless.
    """

    __slots__ = ("details", "collection", "changes", "client")

    def __init__(
        self,
        details: Optional[Dict[str, Any]] = None,
        *,
        collection: Any = None,
        client: Optional[str] = None,
    ) -> None:
        self.details = dict(details or {})
        self.collection = collection
        self.changes: Dict[str, Any] = {}
        self.client = client  # the app that sent the request (6.5a)


class _Subscriber:
    __slots__ = ("queue", "dropped", "ready", "types", "resources", "grants", "wake")

    def __init__(
        self,
        session_id: str,
        after_seq: int,
        *,
        profile: str,
        types: Optional[FrozenSet[str]],
        resources: Optional[FrozenSet[str]],
        grants: Optional[FrozenSet[str]],
        wake: Callable[[], None],
    ) -> None:
        self.wake = wake  # tells the stream to drain; must not block
        self.types = types
        self.resources = resources
        self.grants = grants
        self.queue: Deque[Dict[str, Any]] = deque(maxlen=MAX_QUEUED)
        self.dropped = 0
        # Registration and its boundary are captured under the publish lock.
        # Kept outside the bounded queue, so overflow cannot displace ready.
        self.ready = {
            "type": "ready",
            "session_id": session_id,
            "profile": profile,
            "after_seq": after_seq,
            "ts": int(time.time() * 1000),
        }

    def accepts(self, type: str) -> bool:
        if self.grants is not None and not event_permitted(self.grants, type):
            return False
        if type == DAY_CHANGED:
            return self.types is None or bool({"change", DAY_CHANGED} & self.types)
        if type.startswith(ADDON_EVENT_PREFIX):
            if self.types is not None and type in self.types:
                return True
            if self.resources is not None:
                return ADDONS in self.resources and (self.types is None or "change" in self.types)
            return self.types is None
        is_data = type in DATA_EVENT_TYPES
        if self.types is not None and type not in self.types:
            if not (is_data and "change" in self.types):
                return False
        return not is_data or self.resources is None or type.split(".", 1)[0] in self.resources


class EventBroker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._subscribers: Dict[int, _Subscriber] = {}
        self._next_token = 1
        self._draining = True
        # Why the last session ended, for its streams' close event.
        self.close_reason = "shutdown"
        self._session_id: Optional[str] = None
        self._profile = ""
        self._collection: Any = None
        # ChangeScan for Anki-side changes; set by the app once a session starts.
        self.scanner: Any = None
        # DayWatch for Anki's day changing; set alongside the scanner.
        self.day_watch: Any = None
        # Whether FSRS was on at the last look; a change alters what apps can do.
        self._fsrs: Optional[bool] = None

    def start_session(self, collection: Any, profile: str = "") -> str:
        """Start a server/collection lifetime; old tokens stay closed forever."""
        with self._lock:
            self._subscribers.clear()
            self.scanner = None
            self.day_watch = None
            self._session_id = uuid4().hex
            self._profile = profile
            self._collection = collection
            self._seq = 0
            self._draining = False
            self._fsrs = _fsrs_enabled(collection)
            return self._session_id

    def subscribe(
        self,
        *,
        types: Optional[FrozenSet[str]] = None,
        resources: Optional[FrozenSet[str]] = None,
        grants: Optional[FrozenSet[str]] = None,
        wake: Callable[[], None] = lambda: None,
    ) -> Optional[int]:
        """`grants`: the caller's; None (internal use and tests) sends every kind."""
        with self._lock:
            if self._draining or self._session_id is None:
                return None
            if not self._subscribers and self.scanner is not None:
                # Nobody saw earlier changes; the new client loads on `ready`.
                self.scanner.since = int(time.time())
            token = self._next_token
            self._next_token += 1
            self._subscribers[token] = _Subscriber(
                self._session_id,
                self._seq,
                profile=self._profile,
                types=types,
                resources=resources,
                grants=grants,
                wake=wake,
            )
            return token

    def ready(self, token: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            sub = self._subscribers.get(token)
            return dict(sub.ready) if sub is not None else None

    def unsubscribe(self, token: int) -> None:
        with self._lock:
            self._subscribers.pop(token, None)

    def has_subscribers(self) -> bool:
        """Hook callbacks skip payload/undo-label work when nobody is listening."""
        with self._lock:
            return bool(self._subscribers)

    def wants(self, type: str) -> bool:
        """Skip computing an event nobody would receive."""
        with self._lock:
            subs = list(self._subscribers.values())
        return any(sub.accepts(type) for sub in subs)

    def has_change_subscribers(self) -> bool:
        """Avoid preparing changed IDs for answer/sync-only listeners."""
        with self._lock:
            return any(
                sub.types is None or "change" in sub.types or bool(sub.types & DATA_EVENT_TYPES)
                for sub in self._subscribers.values()
            )

    def publish(self, type: str, *, collection: Any = None, **payload: Any) -> None:
        """Fan out live events; reject a late operation from an old collection."""
        with self._lock:
            if self._draining:
                return
            if (
                collection is not None
                and self._collection is not None
                and collection is not self._collection
            ):
                return
            if type in ("change", "reset"):
                for event in _collection_events(payload, broad=type == "reset"):
                    self._enqueue_locked(event["type"], event)
            else:
                self._enqueue_locked(type, payload)

    def _enqueue_locked(self, type: str, payload: dict) -> None:
        self._seq += 1
        event = {
            **payload,
            "type": type,
            "seq": self._seq,
            "session_id": self._session_id,
            "ts": int(time.time() * 1000),
        }
        for sub in self._subscribers.values():
            if not sub.accepts(type):
                continue
            if len(sub.queue) == sub.queue.maxlen:
                sub.dropped += 1
            sub.queue.append(event)
            sub.wake()

    def publish_access(self) -> None:
        """Tell every stream to fetch /v1/capabilities again; no details."""
        with self._lock:
            if self._draining:
                return
            for sub in self._subscribers.values():
                if len(sub.queue) == sub.queue.maxlen:
                    sub.dropped += 1
                sub.queue.append({"type": ACCESS_CHANGED, "ts": int(time.time() * 1000)})
                sub.wake()

    def check_fsrs(self) -> None:
        """Main thread, after a config change: FSRS on or off changes the report."""
        with self._lock:
            collection, before = self._collection, self._fsrs
        now = _fsrs_enabled(collection)
        if now is None or now == before:
            return
        with self._lock:
            self._fsrs = now
        if before is not None:
            self.publish_access()

    def drain(self, token: int) -> List[Dict[str, Any]]:
        """Pending events, or a gap replacing the incomplete subscriber backlog."""
        with self._lock:
            sub = self._subscribers.get(token)
            if sub is None:
                return []
            events = list(sub.queue)
            sub.queue.clear()
            if sub.dropped:
                discarded = sub.dropped + len(events)
                sub.dropped = 0
                # Connection-local control: no global event ID. The boundary
                # and discard happen under the same lock as live publication.
                return [
                    {
                        "type": "gap",
                        "after_seq": self._seq,
                        "session_id": self._session_id,
                        "ts": int(time.time() * 1000),
                        "reason": "lagged",
                        "discarded": discarded,
                    }
                ]
            return events

    def begin_drain(self, session_id: Optional[str] = None, reason: str = "shutdown") -> None:
        """Close streams, unless this is a late shutdown from an older server."""
        with self._lock:
            if session_id is not None and session_id != self._session_id:
                return
            if not self._draining:
                self.close_reason = reason
            self._draining = True
            for sub in self._subscribers.values():
                sub.wake()
            self._subscribers.clear()
            self._collection = None
            self.scanner = None
            self.day_watch = None

    @property
    def session_id(self) -> Optional[str]:
        """This server's session: a new one each time a profile opens (and
        the server starts), so a client can tell a restart or a switch."""
        return self._session_id

    def is_draining(self, token: Optional[int] = None) -> bool:
        with self._lock:
            return self._draining or (token is not None and token not in self._subscribers)

    def reset(self) -> None:
        """Test helper: start an isolated, unbound session with no subscribers."""
        self.start_session(None)


def _fsrs_enabled(collection: Any) -> Optional[bool]:
    if collection is None:
        return None
    try:
        return bool(collection.get_config("fsrs", default=False))
    except Exception:  # closing, or a stand-in collection
        return None


def event_permitted(grants: FrozenSet[str], type: str) -> bool:
    """Review events need events:reviews, data events and day.changed
    events:changes, add-on events read:addons (like add-on reads)."""
    if type == "cards.answered" or type.startswith("reviews."):
        return allows(grants, "events:reviews")
    if type.startswith(ADDON_EVENT_PREFIX):
        return allows(grants, "read:addons")
    return type not in DATA_EVENT_TYPES | {DAY_CHANGED} or allows(grants, "events:changes")


# Module singleton, mirroring adapters.jobs.jobs.
broker = EventBroker()

# Each Anki change flag names the resources whose own rows it changes. Clients
# showing a search also listen to every resource the search names.
_AFFECTED_RESOURCES = {
    "note": {"notes"},
    "note_text": {"notes"},
    "card": {"cards"},
    "deck": {"decks"},
    "notetype": {"note_types"},
    "tag": {"tags"},
    "config": {"config"},
    "deck_config": {"decks"},
    # Scheduling changes can add review log rows (answers, due-date changes).
    "study_queues": {"scheduler", "reviews"},
}
_UI_FLAGS = {"mtime", "browser_table", "browser_sidebar"}
# Flags after which a deck's due counts may differ.
_COUNT_FLAGS = {"card", "deck", "deck_config", "study_queues"}


def affected_resources(flags: List[str]) -> List[str]:
    """Conservative view invalidation, including related data and future flags."""
    resources: set[str] = set()
    for flag in flags:
        if flag in _AFFECTED_RESOURCES:
            resources.update(_AFFECTED_RESOURCES[flag])
        elif flag not in _UI_FLAGS:
            return ["collection"]
    return sorted(resources) if resources else ["collection"]


def _changed_flags(changes: Any) -> List[str]:
    """True flags of an OpChanges, by descriptor - version-proof. The "kind"
    skip mirrors Anki's own op_made_changes (defensive; no such field on
    either pinned version)."""
    return [
        f.name
        for f in changes.DESCRIPTOR.fields
        if f.name != "kind" and getattr(changes, f.name, False)
    ]


# Ordinary UI text edits use these flags. Keep API writes, untagged undo,
# card creation/deletion, and unknown future changes visible.
_UI_TEXT_FLAGS = {"note", "note_text", "mtime", "browser_table", "browser_sidebar"}


def is_ui_text_update(changes: Any, handler: Any) -> bool:
    if handler is None or isinstance(handler, ApiOp):
        return False
    return {"note", "note_text"} <= set(_changed_flags(changes)) <= _UI_TEXT_FLAGS


def dispatch_op(changes: Any, handler: Any, label: Optional[str] = None) -> None:
    """
    Route an operation_did_execute fire:
    - no flags true -> dropped (indistinguishable from a no-op; Tsunagi ops
      whose backend call returns no OpChanges land here)
    - every flag true + no handler is Anki's synthesized "everything may have
      changed" (legacy mw.reset(), fired after sync) -> `reset`
    - Tsunagi's own writes -> `change` now, origin "api", with recorded IDs
    - anything else -> the change scanner's next burst. Without a scanner
      (headless), `change` now, and editor typing is dropped.
    - ops that can move due counts, from either side, also queue
      `decks.counts` for the scanner's next quiet point.
    `label` comes from Anki's undo status. Only use it when a handler
    identifies the operation: after an untagged undo it names the next
    undoable action, not the change that just completed.
    """
    flags = _changed_flags(changes)
    if not flags:
        return
    if {"config", "deck_config"}.intersection(flags):
        broker.check_fsrs()
    scanner = broker.scanner
    total = sum(1 for f in changes.DESCRIPTOR.fields if f.name != "kind")
    if handler is None and len(flags) == total:
        broker.publish("reset")
        if scanner is not None:
            scanner.rebase()
            scanner.mark_counts()
        return
    api = isinstance(handler, ApiOp)
    counts = bool(_COUNT_FLAGS.intersection(flags))
    if scanner is not None and not api:
        scanner.mark(flags, typing=is_ui_text_update(changes, handler), counts=counts)
        return
    if scanner is not None and counts:
        scanner.mark_counts()
    if is_ui_text_update(changes, handler):
        return
    origin = "api" if api else None if handler is None else "ui"
    anki: dict = {"changes": flags}
    if label and handler is not None:
        anki["label"] = label
    record_changes = handler.changes if api else {}
    if scanner is not None and record_changes:
        scanner.reported(record_changes)
    broker.publish(
        "change",
        **({"changes": record_changes} if record_changes else {}),
        collection=handler.collection if api else None,
        by=origin,
        affected=affected_resources(flags),
        **({"app": handler.client} if api and handler.client else {}),
        anki=anki,
    )


def publish_review(card: Any, ease: int, *, origin: str = "ui", collection: Any = None) -> None:
    """An answered card. Anki reloads the card after answering, so its new
    state costs no extra read; fields match /v1/cards rows."""
    state = getattr(card, "memory_state", None)
    caller = current_caller.get() if origin == "api" else None
    broker.publish(
        "cards.answered",
        collection=collection,
        by=origin,
        **({"app": caller.name} if caller else {}),
        card_id=int(card.id),
        rating=int(ease),
        interval=int(card.ivl),
        due=int(card.due),
        queue=int(card.queue),
        memory_state=None
        if state is None
        else {"stability": state.stability, "difficulty": state.difficulty},
    )


def publish_sync(phase: str) -> None:
    broker.publish("sync", phase=phase)
