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

FOREVER = float("inf")

closing = threading.Event()


def wait(event: threading.Event, timeout: float) -> bool:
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
    from .settings import settings

    return float(settings.get("op_timeout_seconds", 15))


write_journal: ContextVar[Optional[Any]] = ContextVar("write_journal", default=None)
_in_step: ContextVar[bool] = ContextVar("_in_step", default=False)


class ValueWithChanges:
    """
    CollectionOp hands `.changes` to operation_did_execute - which is what makes Anki's open
    windows (the browser especially) repaint after an API mutation. aqt passes `.changes` to the
    hook verbatim and col.op_made_changes() expects the bare message.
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
        # An Anki op reports back on this thread, so waiting here can only time out.
        raise RuntimeError(
            f"{what} called on Anki's main thread, which can't wait for its "
            "result; call it from another thread, or use the *_run_async form"
        )
    limit = op_timeout() if timeout is None else timeout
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
    if threading.current_thread() is threading.main_thread():
        return fn()

    def begin(ok: Callable[[Any], None], fail: Callable[[BaseException], None]) -> None:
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
    return result.result()


def on_main(func: Callable[P, R]) -> Callable[P, R]:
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
    if reader := read_only.get():
        name = getattr(fn, "__qualname__", repr(fn))
        on_failure(
            RuntimeError(
                f"{reader} started the collection write {name}. Declare a write permission, "
                "or use a query op if it changes nothing."
            )
        )
        return
    collection = mw.col
    caller = current_caller.get()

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
            # The op thread does not inherit the request's context.
            token = current_caller.set(caller)
            try:
                result = fn(col, *args, **kwargs)
            finally:
                current_caller.reset(token)
            if isinstance(result, ValueWithChanges) and result.event_changes:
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

        op = CollectionOp(
            parent=mw,
            op=cast(
                Callable[[Collection], Any],
                wrapped_op,
            ),  # type: ignore[arg-type]
        )
        op.success(_success)
        op.failure(_failure)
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
    def decorate(f: Callable[Concatenate[Collection, P], R]) -> Callable[P, R]:
        @wraps(f)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            details = event_details(*args, **kwargs) if event_details else None
            return collection_op_call(f, *args, event_details=details, **kwargs)

        return wrapper  # type: ignore[return-value]

    if func is not None:
        return decorate(func)
    return decorate
