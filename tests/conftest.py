import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Run tests against the exact vendored runtime stack. Kiso's pytest plugin
# vendors it when lib/shared isn't current (`kiso vendor` does it by hand).
_SHARED = ROOT / "lib" / "shared"
if not _SHARED.is_dir():
    raise RuntimeError(
        "lib/shared missing - install Kiso (it vendors on pytest's start), or run `kiso vendor`"
    )

for p in (str(_SHARED), str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

# The real Anki library is a test dependency: tests run against the actual
# Rust backend, not a hand-written imitation of it. A fake collection hid four
# return-path bugs across M5 - see the M5c section of the plan.
try:
    import anki.collection
except ImportError as exc:  # pragma: no cover - environment guard
    raise RuntimeError(
        "the anki library is missing - tests run against a real collection.\n"
        "  install it with: python -m pip install 'anki==26.8.1'\n"
        "(26.08 is our declared floor; CI also runs the latest release)"
    ) from exc

# aqt calls this during startup; pylib on its own leaves anki.lang.current_i18n
# as None, and anything routed through the Rust backend's text helpers -
# anki.utils.field_checksum / strip_html_media, which the AnkiConnect duplicate
# check uses - raises AttributeError without it. Inside Anki this is already
# done for us, so it belongs in the harness rather than in tsunagi.
import anki.lang  # noqa: E402

anki.lang.set_lang("en_US")


# Anki prints many deprecation notices instead of raising warnings. Kiso's
# pytest plugin records each with the test that triggered it, and
# KISO_STRICT_ANKI_NOTICES=1 (the Anki watch) fails the run when any appear.
# It also bundles Kiso into tsunagi/_kiso before the tests import it.


# Install fake aqt modules BEFORE any test module imports tsunagi's
# Anki-facing code (conftest execution precedes test-module collection).
# Only aqt is stubbed - it drags in Qt, and its threading is what we want to
# short-circuit. `anki` above is the genuine package.
from fakes.anki_stubs import install, mw  # noqa: E402

install()

# Import the inner runtime package before pytest sets up the repository package.
# Both directories are named "tsunagi" in the usual checkout. Without this,
# selections with no collection-time runtime imports can bind the root add-on
# bootstrap as sys.modules["tsunagi"], hiding tsunagi.adapters from fixtures.
import tsunagi  # noqa: E402, F401


@pytest.fixture()
def col(tmp_path):
    """A real, empty Anki collection assigned to the fake mw.col."""
    from anki.collection import Collection

    mw.col = Collection(str(tmp_path / "collection.anki2"))
    try:
        yield mw.col
    finally:
        mw.col.close()
        mw.col = None


@pytest.fixture()
def answer_cards(col):
    """
    Answer queued cards through the real scheduler.

    The only honest way to get review history: real revlog rows, real
    intervals, and - with FSRS on - real memory state computed by Anki rather
    than values we made up. Returns how many it actually got through.
    """

    def answer(count=1, rating="good"):
        from anki.cards import Card
        from anki.scheduler.v3 import CardAnswer

        # build_answer takes the protobuf enum, which is 0-based - revlog.ease
        # ends up as rating + 1. Passing the button number straight in silently
        # answers one grade too high, so go through the names.
        ratings = {
            "again": CardAnswer.AGAIN,
            "hard": CardAnswer.HARD,
            "good": CardAnswer.GOOD,
            "easy": CardAnswer.EASY,
        }
        done = 0
        for _ in range(count):
            queued = col.sched.get_queued_cards(fetch_limit=1)
            if not queued.cards:
                break
            top = queued.cards[0]
            card = Card(col, backend_card=top.card)
            card.start_timer()
            col.sched.answer_card(
                col.sched.build_answer(card=card, states=top.states, rating=ratings[rating])
            )
            done += 1
        return done

    return answer


@pytest.fixture()
def reset_settings():
    """Pin the live settings singleton to defaults for the test's duration."""
    from tsunagi.adapters.config import DEFAULTS
    from tsunagi.adapters.settings import settings

    settings.configure(dict(DEFAULTS), persist=None)
    yield settings
    settings.configure(dict(DEFAULTS), persist=None)


@pytest.fixture()
def local_caller(reset_settings):
    """For handlers called directly: the caller the middleware would set for a
    keyless request from this computer (re-resolved live by event streams)."""
    from tsunagi.shared.permissions import current_caller

    token = current_caller.set(reset_settings.resolve_caller(None, True))
    yield
    current_caller.reset(token)


@pytest.fixture()
def review_events(reset_settings):
    """Stream tests also use review events, which only the Everything role gets.
    Also sets the caller, for tests that call stream_events directly."""
    from tsunagi.shared.permissions import current_caller

    reset_settings.update(no_key_local_role="everything")
    token = current_caller.set(reset_settings.resolve_caller(None, True))
    yield reset_settings
    current_caller.reset(token)


@pytest.fixture()
def client(col, reset_settings):
    """TestClient over the real full app (auth off, no Origin header sent)."""
    from fastapi.testclient import TestClient

    from tsunagi.app import app

    # From this computer (peer and Host loopback), like a local tool.
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    """A focused test run must still catch broken registrations and layer violations."""
    if hasattr(session.config, "workerinput"):  # The main process checks the sources once.
        kiso = sys.modules.get("kiso_dev.notices")
        session.config.workeroutput["anki_notices"] = kiso.notices if kiso else []
        return
    if exitstatus == pytest.ExitCode.OK and not session.config.option.collectonly:
        from tools.check import source_errors

        if errors := list(source_errors()):
            pytest.exit(
                "Source checks failed\n" + "\n".join(errors),
                returncode=pytest.ExitCode.TESTS_FAILED,
            )


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node):
    """Let Kiso report, or fail on, Anki deprecation notices recorded in xdist workers."""
    if found := getattr(node, "workeroutput", {}).get("anki_notices"):
        notices = sys.modules["kiso_dev.notices"].notices
        notices.extend(notice for notice in found if notice not in notices)
