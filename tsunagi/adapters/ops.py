from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future
from contextvars import ContextVar
from functools import wraps
from typing import Any, Callable, Optional, TypeVar, cast

from anki.collection import Collection
from aqt import mw
from aqt.operations import CollectionOp, QueryOp
from typing_extensions import Concatenate, ParamSpec

from ..shared.errors import AnkiBusyError, CollectionUnavailableError
from ..shared.permissions import current_caller, read_only
from .event_results import freeze_changes
from .events import ApiOp, broker

P = ParamSpec("P")
R = TypeVar("R")

# timeout=FOREVER waits for as long as it takes (sync, add-on jobs).
# timeout=None means op_timeout().
FOREVER = float("inf")

# Set while a stop that blocks Anki's main thread (closing the profile) shuts
# the server down: requests waiting on that thread can't finish, so they end
# at once with a 503, not as 500s cut off by uvicorn's shutdown limit (6.80).
closing = threading.Event()


def wait(event: threading.Event, timeout: float) -> bool:
    """event.wait(timeout), FOREVER for no limit; ended early by `closing` with
    a 503. Requests wait on Anki through this."""
    deadline = time.monotonic() + timeout
    while not event.wait(max(0.0, min(0.05, deadline - time.monotonic()))):
        if closing.is_set():
            raise CollectionUnavailableError(
                "Anki is closing the collection; the request didn't finish"
            )
        if time.monotonic() >= deadline:
            return False
    return True


def op_timeout() -> float:
    """How long a request waits for Anki: the op_timeout_seconds setting, as
    it is now. The one place it is read; tests replace this function."""
    from .settings import settings

    return float(settings.get("op_timeout_seconds", 15))


# The request's idempotency journal (adapters/idempotency.py), set by the
# middleware when the request carries an Idempotency-Key: each step a write
# takes (`recorded`) records its result there, and a retry gets them back
# instead of running them again.
write_journal: ContextVar[Optional[Any]] = ContextVar("write_journal", default=None)
# Inside a recorded step: steps it starts belong to it, not to the journal,
# so a replay (which skips the step) leaves the later steps where they were.
_in_step: ContextVar[bool] = ContextVar("_in_step", default=False)


class ValueWithChanges:
    """
    Return this from a collection-op adapter to carry a caller-facing value
    AND the backend's real OpChanges. CollectionOp hands `.changes` to
    operation_did_execute - which is what makes Anki's open windows (the
    browser especially) repaint after an API mutation, and what puts the true
    flags on the event stream - while `_success` unwraps `.value` for the
    caller. Without it the op reports a fabricated blank OpChanges: no
    repaint, no event.

    Wrapper protos (OpChangesWithCount/WithId/...) are unwrapped to the inner
    OpChanges here, because aqt passes `.changes` to the hook verbatim and
    col.op_made_changes() expects the bare message.

    event_changes is an optional factory of resource fetch/remove IDs.
    Declare only fully covered resources and use existing operation results;
    the runner copies them before success callbacks, only for data listeners.
    """

    __slots__ = ("value", "changes", "event_changes")

    def __init__(
        self, value: Any, changes: Any, *, event_changes: Optional[Callable[[], dict]] = None
    ) -> None:
        self.value = value
        self.event_changes = event_changes
        self.changes = getattr(changes, "changes", changes)


def _wait(
    done: threading.Event,
    box: dict[str, Any],
    timeout: Optional[float],
    what: str,
    result_on_main: bool = False,
) -> Any:
    if (
        result_on_main
        and not done.is_set()
        and threading.current_thread() is threading.main_thread()
    ):
        # An Anki op reports back on this thread, so waiting here can only
        # time out (backlog 8.13). The op has started and still finishes.
        raise RuntimeError(
            f"{what} called on Anki's main thread, which can't wait for its "
            "result; call it from another thread, or use the *_run_async form"
        )
    limit = op_timeout() if timeout is None else timeout
    # Event.wait rejects an infinite timeout, so FOREVER is no timeout at all.
    if not wait(done, limit):
        raise AnkiBusyError(f"{what} timed out; Anki may be busy or blocked by a dialog")
    if "exc" in box:
        raise box["exc"]
    return box.get("result")


def recorded(
    begin: Callable[[Callable[[Any], None], Callable[[BaseException], None]], None],
    timeout: Optional[float] = None,
    what: str = "Write operation",
    rerun_if: Optional[Callable[[Any], bool]] = None,
    result_on_main: bool = False,
) -> Any:
    """
    One step of a write: `begin(done, fail)` starts it and calls one of them
    when it ends, however late. Waits `timeout` like any write (503 past it,
    while the step carries on). Under an Idempotency-Key the step is recorded
    in the request's journal (6.64, 6.74): a retry gets its result instead of
    running it again, or waits for it while it still runs. A step that failed
    runs again, as does one whose result `rerun_if` says failed later (a job).
    """
    journal = write_journal.get()
    if journal is not None and not _in_step.get():

        def step(ok: Callable[[Any], None], fail: Callable[[BaseException], None]) -> None:
            token = _in_step.set(True)
            try:
                begin(ok, fail)
            finally:
                _in_step.reset(token)

        return journal.run(step, timeout, rerun_if)
    done = threading.Event()
    box: dict[str, Any] = {}

    def ok(result: Any) -> None:
        box["result"] = result
        done.set()

    def fail(exc: BaseException) -> None:
        box["exc"] = exc
        done.set()

    begin(ok, fail)
    return _wait(done, box, timeout, what, result_on_main)


def call_on_main(
    fn: Callable[P, R], /, *args: P.args, timeout: Optional[float] = None, **kwargs: P.kwargs
) -> R:
    """
    Run `fn(*args, **kwargs)` on Anki's UI thread and return its result.
    - If already on the UI thread, runs inline.
    - Raises AnkiBusyError if the UI thread doesn't respond within `timeout`
      (default: op_timeout(); FOREVER waits as long as it takes).
    - Propagates the original exception from the UI thread.
    - A step of the request's write (`recorded`): a keyed retry doesn't run
      it again, even after a 503 whose call ran later.
    """
    if threading.current_thread() is threading.main_thread():
        return fn(*args, **kwargs)

    def begin(ok: Callable[[Any], None], fail: Callable[[BaseException], None]) -> None:
        def _call() -> None:
            try:
                result = fn(*args, **kwargs)
            except BaseException as e:
                fail(e)
            else:
                ok(result)

        mw.taskman.run_on_main(_call)

    return cast(R, recorded(begin, timeout, "Main-thread call"))


def call_on_main_interactive(fn: Callable[[], R]) -> R:
    """Bound UI dispatch, then wait for user interaction without a deadline.

    A request that expires before dispatch is cancelled, so its queued callback
    cannot open a dialog after the caller has received a timeout.
    """
    if threading.current_thread() is threading.main_thread():
        return fn()

    def begin(ok: Callable[[Any], None], fail: Callable[[BaseException], None]) -> None:
        # Blocks until the user is done. A timed-out dispatch is cancelled,
        # so recording it as failed (a retry runs it again) is safe.
        try:
            ok(_interactive(fn))
        except BaseException as e:
            fail(e)

    return cast(R, recorded(begin, FOREVER))


def _interactive(fn: Callable[[], R]) -> R:
    started = threading.Event()
    result: Future[R] = Future()

    def run() -> None:
        if not result.set_running_or_notify_cancel():
            return
        started.set()
        try:
            result.set_result(fn())
        except BaseException as exc:
            result.set_exception(exc)

    mw.taskman.run_on_main(run)
    if not wait(started, op_timeout()) and result.cancel():
        raise AnkiBusyError(
            "Main-thread dispatch timed out; Anki did not accept the dialog request"
        )
    # If dispatch won the race with the timeout, it now owns the request.
    return result.result()


def on_main(func: Callable[P, R]) -> Callable[P, R]:
    """
    Decorator: ensure the wrapped function executes on Anki's UI thread.
    Usage:
        @on_main
        def list_models() -> list[NoteTypeInfo]:
            ...
    """

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return call_on_main(func, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


def query_op_call(
    fn: Callable[Concatenate[Collection, P], R],
    /,
    *args: P.args,
    timeout: Optional[float] = None,
    **kwargs: P.kwargs,
) -> R:
    """
    Run 'fn(col, *args, **kwargs)' via QueryOp in a worker thread.
    Blocks caller until done (raises AnkiBusyError on timeout). No progress UI.
    """
    done = threading.Event()
    box: dict[str, Any] = {}

    def start_on_main() -> None:
        if mw.col is None:
            box.setdefault("exc", CollectionUnavailableError())
            done.set()
            return

        def _success(res: Any) -> None:
            box.setdefault("result", res)
            done.set()

        def _failure(exc: Exception) -> None:
            box.setdefault("exc", exc)
            done.set()

        op = QueryOp(
            parent=mw,
            op=lambda col: fn(col, *args, **kwargs),
            success=_success,
        )
        op.failure(_failure)
        op.run_in_background()

    if threading.current_thread() is threading.main_thread():
        start_on_main()
    else:
        mw.taskman.run_on_main(start_on_main)

    return cast(R, _wait(done, box, timeout, "Read operation", result_on_main=True))


def query_op_run_async(
    fn: Callable[[Collection], R],
    *,
    on_success: Callable[[R], None],
    on_failure: Callable[[Exception], None],
) -> None:
    """
    Fire-and-forget QueryOp: start 'fn(col)' in a worker thread and return
    immediately. Exactly one of the callbacks fires when the op finishes; both
    run on the Qt main thread, so they must be quick and must not block.
    Used for work that can outlive op_timeout_seconds (FSRS optimization) where the
    caller tracks completion itself (the job store) instead of waiting.
    """

    def start_on_main() -> None:
        if mw.col is None:
            on_failure(CollectionUnavailableError())
            return
        op = QueryOp(parent=mw, op=fn, success=on_success)
        op.failure(on_failure)
        op.run_in_background()

    if threading.current_thread() is threading.main_thread():
        start_on_main()
    else:
        mw.taskman.run_on_main(start_on_main)


def as_query_op(
    func: Callable[Concatenate[Collection, P], R],
) -> Callable[P, R]:
    """Decorator: run function via QueryOp (off UI thread), block for result."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return query_op_call(func, *args, **kwargs)

    return wrapper  # type: ignore[return-value]


def collection_op_run_async(
    fn: Callable[Concatenate[Collection, P], R],
    /,
    *args: P.args,
    on_success: Callable[[Any], None],
    on_failure: Callable[[Exception], None],
    event_details: Optional[dict[str, Any]] = None,
    **kwargs: P.kwargs,
) -> None:
    """Run a write through Anki's CollectionOp, reporting completion via callbacks.

    Fails, whoever the caller is, inside a route or action that declares a read or `public`.
    """
    if reader := read_only.get():
        name = getattr(fn, "__qualname__", repr(fn))
        on_failure(
            RuntimeError(
                f"{reader} started the collection write {name}. Declare a write permission, "
                "or use a query op if it changes nothing."
            )
        )
        return
    # Capture identity only; collection methods still run on Anki's op thread.
    collection = mw.col
    caller = current_caller.get()  # the request's; not visible on the main thread

    def start_on_main() -> None:
        if collection is None or mw.col is not collection:
            on_failure(CollectionUnavailableError())
            return

        def _success(res: Any) -> None:
            # Only Tsunagi's wrapper is unwrapped; an Anki result can have a
            # `value` of its own.
            on_success(res.value if isinstance(res, ValueWithChanges) else res)

        def _failure(exc: Exception) -> None:
            on_failure(exc)

        initiator = ApiOp(
            event_details, collection=collection, client=caller.name if caller else None
        )

        # CollectionOp needs a result with `changes`; a bare value gets none.
        def wrapped_op(col: Collection) -> Any:
            if col is not collection:
                raise CollectionUnavailableError()
            # The request's caller, for what the op publishes itself (review
            # events); the op thread does not inherit the request's context.
            token = current_caller.set(caller)
            try:
                result = fn(col, *args, **kwargs)
            finally:
                current_caller.reset(token)
            if isinstance(result, ValueWithChanges) and result.event_changes:
                # Capture on the collection thread, before Anki's success hook.
                # Event decoration must never turn a successful write into a failure.
                try:
                    if broker.has_change_subscribers():
                        initiator.changes = freeze_changes(result.event_changes())
                except Exception:
                    initiator.changes = {}
                    logging.getLogger(__name__).exception(
                        "Could not prepare changed IDs; using resource invalidation"
                    )
            if hasattr(result, "changes"):
                return result
            from anki.collection import OpChanges

            return ValueWithChanges(result, OpChanges())

        # Cast to appease type checkers: (Collection) -> a result with changes
        op = CollectionOp(
            parent=mw,
            op=cast(
                Callable[[Collection], Any],
                wrapped_op,
            ),  # type: ignore[arg-type]
        )
        op.success(_success)
        op.failure(_failure)
        # Tag the op so operation_did_execute subscribers (the event stream)
        # can attribute the change to the API rather than Anki's own UI, and
        # carry any identity the adapter attached (note_ids etc.).
        op.run_in_background(initiator=initiator)

    def dispatch() -> None:
        try:
            start_on_main()
        except Exception as exc:
            on_failure(exc)

    if threading.current_thread() is threading.main_thread():
        dispatch()
    else:
        try:
            mw.taskman.run_on_main(dispatch)
        except Exception as exc:
            on_failure(exc)


def collection_op_call(
    fn: Callable[Concatenate[Collection, P], R],
    /,
    *args: P.args,
    timeout: Optional[float] = None,
    event_details: Optional[dict[str, Any]] = None,
    **kwargs: P.kwargs,
) -> R:
    """Wait for a CollectionOp result, retaining the ordinary operation deadline."""
    return cast(
        R,
        recorded(
            lambda ok, fail: collection_op_run_async(
                fn, *args, on_success=ok, on_failure=fail, event_details=event_details, **kwargs
            ),
            timeout,
            result_on_main=True,
        ),
    )


def as_collection_op(
    func: Optional[Callable[Concatenate[Collection, P], R]] = None,
    *,
    event_details: Optional[Callable[..., dict[str, Any]]] = None,
) -> Any:
    """
    Decorator: run function via CollectionOp (off UI thread), block for result.
    Bare (`@as_collection_op`) or parameterized: `event_details` is called
    with the wrapper's arguments (i.e. without `col`) and its dict rides on
    the op's event-stream record - how note ids get onto `change` events.
    """

    def decorate(f: Callable[Concatenate[Collection, P], R]) -> Callable[P, R]:
        @wraps(f)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            details = event_details(*args, **kwargs) if event_details else None
            return collection_op_call(f, *args, event_details=details, **kwargs)

        return wrapper  # type: ignore[return-value]

    if func is not None:
        return decorate(func)
    return decorate
