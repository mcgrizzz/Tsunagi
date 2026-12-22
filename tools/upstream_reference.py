"""Load a pinned AnkiConnect reference without starting its server or Qt UI.

Requires aqt (the `qt` environment) and jsonschema 4.18 or later. Since its
October 2026 rewrite, AnkiConnect answers the old actions through
plugin/legacy.py on top of its services; all of that, and its HTTP handler,
runs from the checkout unchanged. Only the host is replaced, the way
AnkiConnect's own tests replace it (tests_api/test_runtime.py, admitted):
Anki's task manager and Qt timers become queues drained after each request,
the main window is a stand-in whose collection the caller gives, and change
notifications go nowhere. No socket is opened and no window is shown, so this
doesn't test socket transport or GUI behavior.

Loading it replaces the test stubs' aqt (tests/fakes/anki_stubs.py) with
Anki's own in sys.modules: in that process, only AnkiConnect can run.
"""

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

UPSTREAM_REVISION = "1f872f9ea7149dc29b362971b4e22dc67a22e41a"


@dataclass
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    content: bytes

    def json(self):
        return json.loads(self.content)


def load_reference(checkout, collection):
    """collection() gives the open collection AnkiConnect works on, None when there's none."""
    checkout = Path(checkout).resolve()
    revision = subprocess.check_output(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    if revision != UPSTREAM_REVISION:
        raise RuntimeError(f"Expected upstream {UPSTREAM_REVISION}, got {revision}")
    subprocess.run(
        ["git", "-C", str(checkout), "diff", "--exit-code", "HEAD", "--", "plugin"],
        check=True,
        stdout=subprocess.DEVNULL,
    )

    if "aqt" in sys.modules and not hasattr(sys.modules["aqt"], "__file__"):  # the stubs'
        for name in [name for name in sys.modules if name == "aqt" or name.startswith("aqt.")]:
            del sys.modules[name]
    if str(checkout) not in sys.path:
        sys.path.insert(0, str(checkout))
    import aqt
    import aqt.operations

    # Imported as "plugin", the add-on doesn't start its server (plugin/__init__.py).
    from plugin import AnkiConnect, util
    from plugin.protocol import Deferred
    from plugin.web import WebRequest

    work, timers = [], []

    def background(task, on_done, **kwargs):
        def run():
            import concurrent.futures

            future = concurrent.futures.Future()
            try:
                future.set_result(task())
            except Exception as error:
                future.set_exception(error)
            on_done(future)

        work.append(run)

    class Host(SimpleNamespace):
        col = property(lambda self: collection())

    # "User 1": Anki's first profile, as notesInfo and getActiveProfile answer it.
    host = Host(
        pm=SimpleNamespace(name="User 1"),
        reviewer=None,
        state="deckBrowser",
        _background_op_count=0,
        addonManager=SimpleNamespace(getConfig=lambda module: util.DEFAULT_CONFIG),
        taskman=SimpleNamespace(run_in_background=background, run_on_main=work.append),
        reset=lambda: None,
    )

    def increase():
        host._background_op_count += 1

    def decrease():
        host._background_op_count -= 1

    host._increase_background_ops, host._decrease_background_ops = increase, decrease
    aqt.mw = host
    aqt.operations.on_op_finished = lambda mw, change, initiator=None: None

    reference = AnkiConnect()
    runtime = reference.runtime
    runtime.schedule = runtime.schedule_later = runtime.operations.schedule = timers.append

    def drain():
        while timers or work:
            (work if work else timers).pop(0)()

    def http_raw_request(content, *, headers=None, method="POST"):
        request = WebRequest(
            method.encode("ascii"),
            {
                key.lower().encode("ascii"): value.encode("utf-8")
                for key, value in (headers or {}).items()
            },
            content,
        )
        reply = reference.server.handlerWrapper(request)
        drain()
        if isinstance(reply, Deferred):
            if not reply.done:
                raise RuntimeError("AnkiConnect left the request unanswered")
            reply = reply.value
        head, body = reply.split(b"\r\n\r\n", 1)
        status, *header_lines = head.decode("utf-8").split("\r\n")
        response_headers = {}
        for line in header_lines:
            key, value = line.split(":", 1)
            response_headers[key.lower()] = value.strip()
        return HttpResponse(int(status.split()[1]), response_headers, body)

    reference.http_raw_request = http_raw_request
    return reference
