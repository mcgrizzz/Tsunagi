"""canAddNote and its variants answer without fetching or saving attachments."""

from pathlib import Path

import pytest
from access import key_required
from test_compat_downloads import download_requests as download_requests
from test_compat_downloads import download_url as download_url

ACTIONS = ["canAddNote", "canAddNoteWithErrorDetail", "canAddNotes", "canAddNotesWithErrorDetail"]


def check(client, note, action="canAddNoteWithErrorDetail"):
    params = {"notes": [note]} if "Notes" in action else {"note": note}
    request = {"action": action, "version": 6, "key": "ro", "params": params}
    reply = client.post("/", json=request).json()
    assert reply["error"] is None
    return reply["result"][0] if "Notes" in action else reply["result"]


def note(front="checked", **attachments):
    return {
        "deckName": "Default",
        "modelName": "Basic",
        "fields": {"Front": front, "Back": ""},
        **attachments,
    }


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("front,can_add", [("new", True), ("existing", False)])
def test_a_read_only_app_can_check_but_changes_no_file(
    client, col, reset_settings, download_url, download_requests, action, front, can_add
):
    reset_settings.update(**key_required("ro", role="read_only"))
    existing = col.new_note(col.models.by_name("Basic"))
    existing["Front"] = "existing"
    col.add_note(existing, col.decks.id("Default"))
    col.media.write_data("photo.png", b"original")
    spec = note(
        front,
        picture={
            "filename": "photo.png",
            "data": "bmV3",
            "deleteExisting": True,
            "fields": ["Back"],
        },
        audio=[
            {"filename": "new.mp3", "data": "bmV3", "fields": ["Back"]},
            {"filename": "far.mp3", "url": download_url + "/200/declared", "fields": ["Back"]},
        ],
    )
    result = check(client, spec, action)
    assert (result["canAdd"] if isinstance(result, dict) else result) is can_add
    assert download_requests == []
    files = {path.name: path.read_bytes() for path in Path(col.media.dir()).iterdir()}
    assert files == {"photo.png": b"original"}
    assert col.find_notes("") == [existing.id]


def test_an_attachment_counts_towards_the_first_field(client):
    picture = {"filename": "only.png", "data": "bmV3", "fields": ["Front"]}
    assert check(client, note("", picture=picture)) == {"canAdd": True}
    assert check(client, note(""))["canAdd"] is False


def test_a_malformed_attachment_is_reported(client):
    result = check(client, note(audio=[False]))
    assert result == {"canAdd": False, "error": "'bool' object is not subscriptable"}
