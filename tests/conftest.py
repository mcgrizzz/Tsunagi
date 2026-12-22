import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_SHARED = ROOT / "lib" / "shared"
if not _SHARED.is_dir():
    raise RuntimeError(
        "lib/shared missing - install Kiso (it vendors on pytest's start), or run `kiso vendor`"
    )

for p in (str(_SHARED), str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    import anki.collection
except ImportError as exc:
    raise RuntimeError(
        "the anki library is missing - tests run against a real collection.\n"
        "  install it with: python -m pip install 'anki==26.8.1'\n"
        "(26.08 is our declared floor; CI also runs the latest release)"
    ) from exc

# aqt calls this during startup; pylib on its own leaves anki.lang.current_i18n as None, and
# anything routed through the Rust backend's text helpers - anki.utils.field_checksum /
# strip_html_media, which the AnkiConnect duplicate check uses - raises AttributeError without it.
import anki.lang  # noqa: E402

anki.lang.set_lang("en_US")


from fakes.anki_stubs import install, mw  # noqa: E402

install()

# Before pytest sets up the repository package: otherwise the add-on's root can become
# sys.modules["tsunagi"], hiding tsunagi.adapters from fixtures.
import tsunagi  # noqa: E402, F401


@pytest.fixture()
def col(tmp_path):
    from anki.collection import Collection

    mw.col = Collection(str(tmp_path / "collection.anki2"))
    try:
        yield mw.col
    finally:
        mw.col.close()
        mw.col = None


@pytest.fixture()
def answer_cards(col):
    def answer(count=1, rating="good"):
        from anki.cards import Card
        from anki.scheduler.v3 import CardAnswer

        # build_answer takes the protobuf enum, which is 0-based - revlog.ease
        # ends up as rating + 1.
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
    from tsunagi.adapters.config import DEFAULTS
    from tsunagi.adapters.settings import settings

    settings.configure(dict(DEFAULTS), persist=None)
    yield settings
    settings.configure(dict(DEFAULTS), persist=None)


@pytest.fixture()
def local_caller(reset_settings):
    from tsunagi.shared.permissions import current_caller

    token = current_caller.set(reset_settings.resolve_caller(None, True))
    yield
    current_caller.reset(token)


@pytest.fixture()
def review_events(reset_settings):
    from tsunagi.shared.permissions import current_caller

    reset_settings.update(no_key_local_role="everything")
    token = current_caller.set(reset_settings.resolve_caller(None, True))
    yield reset_settings
    current_caller.reset(token)


@pytest.fixture()
def client(col, reset_settings):
    from fastapi.testclient import TestClient

    from tsunagi.app import app

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    if hasattr(session.config, "workerinput"):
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
    if found := getattr(node, "workeroutput", {}).get("anki_notices"):
        notices = sys.modules["kiso_dev.notices"].notices
        notices.extend(notice for notice in found if notice not in notices)
