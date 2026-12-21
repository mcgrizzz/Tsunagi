"""The end-to-end benchmark workloads give the same answer through both Tsunagi APIs.

Runs the real runner against the real app over HTTP, on a disposable collection
shaped like the testing profile (Kiku in a Mining deck). Timings here mean
nothing; the live desktop run is in docs/benchmarks.md.
"""

import asyncio
import socket
import threading
import time
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

from tools import benchmark_workloads as bw


@pytest.fixture()
def server(col, reset_settings, monkeypatch):
    import aqt

    from tsunagi.app import app

    monkeypatch.setattr(aqt.mw, "pm", SimpleNamespace(name="Bench"), raising=False)
    # The Browser closed, as on the benchmark profile (Game Sentence Miner asks for its selection).
    monkeypatch.setattr(
        aqt, "dialogs", SimpleNamespace(_dialogs={"Browser": (None, None)}), raising=False
    )
    mm = col.models
    for note_type_name in (bw.MODEL, "Kiku+"):  # the profile also has a second note type
        model = mm.new(note_type_name)
        for name in (
            bw.TERM_FIELD,
            "ExpressionReading",
            "Sentence",
            "ExpressionAudio",
            "Picture",
            "SentenceAudio",
            "SentenceFurigana",
            "ExpressionFurigana",
            "MainDefinition",
            "MiscInfo",
        ):
            mm.add_field(model, mm.new_field(name))
        template = mm.new_template("Card 1")
        template["qfmt"], template["afmt"] = "{{Expression}}", "{{Sentence}}"
        mm.add_template(model, template)
        mm.add(model)
    model, mining = mm.by_name(bw.MODEL), col.decks.id("Mining")
    for i in range(12):
        note = col.new_note(model)
        note[bw.TERM_FIELD] = f"word{i}"
        col.add_note(note, mining)
    # Saved under both note types, like よし: Yomitan lists both notes.
    old = col.new_note(mm.by_name("Kiku+"))
    old[bw.TERM_FIELD] = "word3"
    col.add_note(old, mining)
    # A small Kaishi 1.5k: five cards, three of them reviewed (set due, which logs a review).
    kaishi = col.decks.id("Kaishi 1.5k")
    for i in range(5):
        note = col.new_note(mm.by_name("Basic"))
        note["Front"], note["Back"] = f"kaishi{i}", f"reading{i}"
        col.add_note(note, kaishi)
    col.sched.set_due_date(sorted(col.find_cards('"deck:Kaishi 1.5k"'))[:3], "3")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(5)


WORKLOADS = [
    "mine_session",
    "client_settings",
    "sync_notes_batch",
    "first_page_cards",
    "known_words_snapshot",
    "mine_with_media",
    "enrich_mined_note",
    "popup_mine",
    "stats_refresh",
    "known_words_import",
    "bulk_add_notes",
]


def run(url, implementation, tmp_path):
    report = {"workloads": []}
    args = SimpleNamespace(
        url=url,
        profile="Bench",
        implementation=implementation,
        workloads=WORKLOADS,
        repeats=1,
        api_key_env="TSUNAGI_TEST_NO_KEY",
        output=tmp_path / f"{implementation}.json",
    )
    asyncio.run(bw.run(args, report))
    assert report["completed"] and not any(report["leftovers"].values())
    return {e["workload"]: e for e in report["workloads"]}


def test_both_apis_give_the_same_answers_with_fewer_tsunagi_requests(server, tmp_path):
    native, shim = run(server, "native", tmp_path), run(server, "shim", tmp_path)
    for name in WORKLOADS:
        assert native[name]["consistent_result"] and shim[name]["consistent_result"]
        assert native[name]["trials"][1].get("part_sha256") == shim[name]["trials"][1].get(
            "part_sha256"
        )
        assert (
            native[name]["trials"][1]["result_sha256"] == shim[name]["trials"][1]["result_sha256"]
        )
    # 10 popups, one word added from each: the check + the duplicates' notes + 2
    # (the note with its files, suspend) through /v1; 3 for the check + 5 through AnkiConnect.
    assert native["mine_session"]["trials"][1]["requests"] == 40
    assert shim["mine_session"]["trials"][1]["requests"] == 80
    # Each timed request is logged in order, by action or path, never with its query.
    log = shim["mine_session"]["trials"][1]["request_log"]
    assert len(log) == 80 and log[0]["what"] == "canAddNotesWithErrorDetail"
    assert all(a["end_ms"] <= b["start_ms"] for a, b in pairwise(log))
    assert {
        r["what"].split("?")[0] for r in native["mine_session"]["trials"][1]["request_log"]
    } <= {"POST /v1/notes:check", "GET /v1/notes", "POST /v1/notes", "POST /v1/cards:suspend"}
    assert (
        native["client_settings"]["trials"][1]["requests"],
        shim["client_settings"]["trials"][1]["requests"],
    ) == (3, 3)
    # One mined note with audio and a picture: the note with its files through /v1;
    # two media stores and the note through AnkiConnect.
    assert (
        native["mine_with_media"]["trials"][1]["requests"],
        shim["mine_with_media"]["trials"][1]["requests"],
    ) == (1, 3)
    # A 20-note file: deck check, then the notes with their pictures through /v1;
    # one multi through AnkiConnect.
    assert (
        native["sync_notes_batch"]["trials"][1]["requests"],
        shim["sync_notes_batch"]["trials"][1]["requests"],
    ) == (2, 1)
    # The first 10 new cards and the total: the page, then every ID, in both.
    assert (
        native["first_page_cards"]["trials"][1]["requests"],
        shim["first_page_cards"]["trials"][1]["requests"],
    ) == (2, 2)
    page = native["first_page_cards"]["result_sample"]
    assert page["total"] == 15 and len(page["cards"]) == 10 and page["cards"][0]["front"] == "word0"
    # Yomine's vocab: both mapped note types, only the fields it reads, asked for as
    # its Tsunagi mode does: the note IDs, those notes, then the latest intervals.
    assert [r["what"] for r in native["known_words_snapshot"]["trials"][1]["request_log"]] == [
        "POST /v1/notes/query",
        "POST /v1/notes/query",
        "POST /v1/reviews/query",
    ]
    vocab = native["known_words_snapshot"]["result_sample"]
    assert len(vocab) == 13 and {v["term"] for v in vocab.values()} == {
        f"word{i}" for i in range(12)
    }
    # The fewest AnkiConnect requests a tool was seen to use for each goal, against the
    # Tsunagi API's (tools/benchmark_workloads.py says which requests each one sends).
    assert {
        n: (native[n]["trials"][1]["requests"], shim[n]["trials"][1]["requests"])
        for n in WORKLOADS[6:]
    } == {
        "enrich_mined_note": (2, 4),
        "popup_mine": (3, 3),
        "stats_refresh": (4, 5),
        "known_words_import": (2, 2),
        "bulk_add_notes": (2, 5),
    }
    # jiten: the three reviewed Kaishi cards are its known words, each with its review.
    imported = native["known_words_import"]["result_sample"]
    assert len(imported["known"]) == 3 and len(imported["reviews"]) == 3
    outcomes = native["sync_notes_batch"]["result_sample"]["outcomes"]
    assert outcomes == ["added"] * 15 + ["duplicate"] * 3 + ["empty", "rejected"]


def test_the_collection_size_comes_with_the_results(server, tmp_path):
    # 12 Kiku notes, the Kiku+ one and 5 Kaishi ones, one card each. The 3 given
    # a due date have review log rows, but Anki doesn't count them as reviews.
    size = asyncio.run(bw.collection(bw.Client(bw.Endpoint.parse(server), None)))
    assert {k: size[k] for k in ("notes", "cards", "reviews", "media_files")} == {
        "notes": 18,
        "cards": 18,
        "reviews": 0,
        "media_files": 0,
    }
    assert size["note_types"] >= 2 and size["decks"] >= 2


def test_a_side_hash_changes_only_with_what_that_side_runs():
    # tools/extract_benchmarks.py --reuse trusts an API's old results while its side's hash holds.
    source = Path(bw.__file__).read_text(encoding="utf-8")
    before = bw.side_sha256(source)

    def changed(old, new):
        assert source.count(old) == 1
        return bw.side_sha256(source.replace(old, new))

    # A workload's Tsunagi API side changes that side only.
    tsunagi = "    async def tsunagi(self, c, ctx, trial):\n        # Yomine's full harvest"
    one = changed(
        tsunagi,
        tsunagi.replace("# Yomine's", "await c.rest('GET', '/v1/health')\n        # Yomine's"),
    )
    assert one["ankiconnect"] == before["ankiconnect"] and one["tsunagi"] != before["tsunagi"]
    # What only describes a workload, and the report writing, change neither side.
    assert (
        changed(
            'name = "known_words_snapshot"\n    source = ("Yomine:',
            'name = "known_words_snapshot"\n    source = ("Yomine (reworded):',
        )
        == before
    )
    assert (
        changed(
            '"limits": ["One new connection',
            '"limits": ["Each request opens a new connection; One new connection',
        )
        == before
    )
    # The client that sends every request is both sides'.
    client = changed(
        "        self.requests += 1\n", "        self.requests += 1\n        self.requests += 0\n"
    )
    assert client["ankiconnect"] != before["ankiconnect"] and client["tsunagi"] != before["tsunagi"]
