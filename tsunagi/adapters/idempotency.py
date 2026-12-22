from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, Tuple

from ..shared.errors import AnkiBusyError, ValidationError
from . import ops

TTL = 600.0
MAX_ENTRIES = 10_000


class _Entry:
    __slots__ = ("fingerprint", "done", "body", "error", "started")

    def __init__(self, fingerprint: str) -> None:
        self.fingerprint = fingerprint
        self.done = threading.Event()
        self.body: Optional[Dict[str, Any]] = None
        self.error: Optional[BaseException] = None
        self.started = time.monotonic()


class IdempotencyStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: "OrderedDict[Tuple[str, ...], _Entry]" = OrderedDict()

    def _expire(self, now: float) -> None:
        expired = []
        for scope, entry in self._entries.items():
            if now - entry.started < TTL:
                break
            if entry.done.is_set():
                expired.append(scope)
        for scope in expired:
            del self._entries[scope]
        dropped = 0
        while len(self._entries) > MAX_ENTRIES:
            oldest = next((s for s, e in self._entries.items() if e.done.is_set()), None)
            if oldest is None:
                break
            del self._entries[oldest]
            dropped += 1
        if dropped:
            logging.getLogger(__name__).warning(
                "Forgot %d Idempotency-Keys before their %d s: more than %d writes kept",
                dropped,
                TTL,
                MAX_ENTRIES,
            )

    def begin(self, scope: Tuple[str, ...], fingerprint: str) -> Tuple[_Entry, bool]:
        with self._lock:
            self._expire(time.monotonic())
            entry = self._entries.get(scope)
            if entry is not None:
                if entry.fingerprint != fingerprint:
                    raise ValidationError(
                        "This Idempotency-Key was already used for a different "
                        "request; use a new key for a new request"
                    )
                return entry, False
            entry = self._entries[scope] = _Entry(fingerprint)
            return entry, True

    def complete(self, entry: _Entry, body: Dict[str, Any]) -> None:
        entry.body = body
        entry.done.set()

    def fail(self, scope: Tuple[str, ...], entry: _Entry, error: BaseException) -> None:
        with self._lock:
            if self._entries.get(scope) is entry:
                del self._entries[scope]
        entry.error = error
        entry.done.set()

    def reset(self) -> None:
        with self._lock:
            self._entries.clear()


store = IdempotencyStore()


def collection() -> str:
    from aqt import mw

    col = mw.col
    return col.path if col is not None else ""


def scope(route: str, key: str) -> Tuple[str, ...]:
    from ..shared.permissions import current_caller

    caller = current_caller.get()
    return (caller.name if caller else "", collection(), route, key)


def fingerprint(*parts: Any) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def run(
    scope: Tuple[str, ...],
    request_fingerprint: str,
    start: Callable[[Callable[[Dict[str, Any]], None], Callable[[BaseException], None]], None],
) -> Tuple[Dict[str, Any], bool]:
    entry, new = store.begin(scope, request_fingerprint)
    if new:
        try:
            start(
                lambda body: store.complete(entry, body),
                lambda error: store.fail(scope, entry, error),
            )
        except BaseException as exc:
            store.fail(scope, entry, exc)
            raise
    if not ops.wait(entry.done, ops.op_timeout()):
        raise AnkiBusyError(
            "Write operation timed out; Anki may be busy or blocked by a "
            "dialog. It may still complete: retry with the same Idempotency-Key"
        )
    if entry.error is not None:
        raise entry.error
    return entry.body or {}, not new


class _Write:
    __slots__ = ("done", "result", "error")

    def __init__(self) -> None:
        self.done = threading.Event()
        self.result: Any = None
        self.error: Optional[BaseException] = None


class _Record:
    def __init__(self, fingerprint: str) -> None:
        self.fingerprint = fingerprint
        self.writes: list = []
        self.first_done = threading.Event()
        self.started = time.monotonic()

    def settled(self) -> bool:
        return self.first_done.is_set() and all(w.done.is_set() for w in self.writes)


class Journal:
    def __init__(self, record: _Record, retry: bool) -> None:
        self.record, self.retry, self.replayed = record, retry, False
        self._next = 0

    def run(
        self,
        start: Callable[[Callable[[Any], None], Callable[[BaseException], None]], None],
        timeout: Optional[float],
        rerun_if: Optional[Callable[[Any], bool]] = None,
    ) -> Any:
        index, self._next = self._next, self._next + 1
        record = self.record
        if self.retry and index >= len(record.writes) and not record.first_done.is_set():
            if not ops.wait(record.first_done, ops.op_timeout()):
                raise AnkiBusyError(
                    "The first request with this Idempotency-Key is still running; "
                    "retry with the same key"
                )
        with _journals.lock:
            write = record.writes[index] if index < len(record.writes) else None
            new = write is None or (
                write.done.is_set()
                and (write.error is not None or (rerun_if is not None and rerun_if(write.result)))
            )
            if new:
                write = _Write()
                if index < len(record.writes):
                    record.writes[index] = write
                else:
                    record.writes.append(write)
        if new:

            def done(result: Any) -> None:
                write.result = result
                write.done.set()

            def fail(error: BaseException) -> None:
                write.error = error
                write.done.set()

            start(done, fail)
        limit = ops.op_timeout() if timeout is None else timeout
        if not ops.wait(write.done, limit):
            raise AnkiBusyError(
                "Write operation timed out; Anki may be busy or blocked by a "
                "dialog. It may still complete: retry with the same Idempotency-Key"
            )
        if write.error is not None:
            raise write.error
        self.replayed = self.replayed or not new
        return write.result


class _Journals:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self._records: "OrderedDict[Tuple[str, ...], _Record]" = OrderedDict()

    def open(self, scope: Tuple[str, ...], fingerprint: str) -> Journal:
        with self.lock:
            now = time.monotonic()
            for old in [
                s for s, r in self._records.items() if r.settled() and now - r.started >= TTL
            ]:
                del self._records[old]
            while len(self._records) > MAX_ENTRIES:
                oldest = next((s for s, r in self._records.items() if r.settled()), None)
                if oldest is None:
                    break
                del self._records[oldest]
            record = self._records.get(scope)
            if record is None:
                self._records[scope] = record = _Record(fingerprint)
                return Journal(record, retry=False)
        if record.fingerprint != fingerprint:
            raise ValidationError(
                "This Idempotency-Key was already used for a different "
                "request; use a new key for a new request"
            )
        return Journal(record, retry=True)

    def close(self, journal: Journal) -> None:
        if not journal.retry:
            journal.record.first_done.set()

    def reset(self) -> None:
        with self.lock:
            self._records.clear()


_journals = _Journals()
open_journal = _journals.open
close_journal = _journals.close
