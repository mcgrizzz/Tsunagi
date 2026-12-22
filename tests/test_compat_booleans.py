"""AnkiConnect's on/off options: "false" and 0 mean off, null the default, and anything else is refused."""

from pathlib import Path

import pytest

from tsunagi.http.compat import actions  # noqa: F401

OFF = [False, "false", " False ", "0", 0]
ON = [True, "true", "1", 1]


def rpc(client, action, **params):
    body = {"action": action, "version": 6, "params": params}
    return client.post("/", json=body).json()


@pytest.fixture()
def note(col):
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note.tags = "front", ["old"]
    col.add_note(note, 1)
    return note


def store(client, value):
    return rpc(client, "storeMediaFile", filename="a.txt", data="bmV3", deleteExisting=value)


def attach(client, value):
    audio = {"filename": "a.txt", "data": "bmV3", "fields": ["Back"], "deleteExisting": value}
    note = {"deckName": "Default", "modelName": "Basic", "fields": {"Front": "x"}, "audio": audio}
    return rpc(client, "addNote", note=note)


@pytest.mark.parametrize("send", [store, attach])
@pytest.mark.parametrize("value,kept", [(v, True) for v in OFF] + [(v, False) for v in ON])
def test_delete_existing(client, col, send, value, kept):
    col.media.write_data("a.txt", b"original")
    assert send(client, value)["error"] is None
    assert (Path(col.media.dir()) / "a.txt").read_bytes() == (b"original" if kept else b"new")


@pytest.mark.parametrize("value", ["no", 2, [], {}])
def test_a_refused_value_keeps_the_file(client, col, value):
    col.media.write_data("a.txt", b"original")
    for send in (store, attach):
        assert send(client, value) == {"result": None, "error": "deleteExisting must be boolean"}
    assert list(col.find_notes("")) == []
    assert (Path(col.media.dir()) / "a.txt").read_bytes() == b"original"


@pytest.mark.parametrize("value", OFF)
def test_add_tags_off_removes(client, col, note, value):
    assert rpc(client, "addTags", notes=[note.id], tags="old", add=value)["error"] is None
    assert col.get_note(note.id).tags == []


@pytest.mark.parametrize("value", [*ON, None])
def test_add_tags_on_adds(client, col, note, value):
    assert rpc(client, "addTags", notes=[note.id], tags="new", add=value)["error"] is None
    assert col.get_note(note.id).tags == ["new", "old"]


@pytest.mark.parametrize("value", OFF)
def test_suspend_off_unsuspends(client, col, note, value):
    [card] = note.card_ids()
    col.sched.suspend_cards([card])
    assert rpc(client, "suspend", cards=[card], suspend=value)["error"] is None
    assert col.get_card(card).queue != -1


@pytest.mark.parametrize("value", [*OFF, None])
def test_risky_columns_need_a_real_yes(client, col, note, value):
    [card] = note.card_ids()
    params = {"card": card, "keys": ["ivl"], "newValues": [77]}
    reply = rpc(client, "setSpecificValueOfCard", **params, warning_check=value)
    assert reply == {"result": False, "error": None}
    assert col.get_card(card).ivl == 0


@pytest.mark.parametrize("value", ON)
def test_risky_columns_with_the_warning(client, col, note, value):
    [card] = note.card_ids()
    params = {"card": card, "keys": ["ivl"], "newValues": [77]}
    reply = rpc(client, "setSpecificValueOfCard", **params, warning_check=value)
    assert reply == {"result": [True], "error": None}
    assert col.get_card(card).ivl == 77


@pytest.mark.parametrize("value", OFF)
def test_create_model_not_cloze(client, col, value):
    reply = rpc(
        client,
        "createModel",
        modelName="Plain",
        inOrderFields=["Front"],
        cardTemplates=[{"Front": "{{Front}}", "Back": "{{Front}}"}],
        isCloze=value,
    )
    assert reply["error"] is None
    assert col.models.by_name("Plain")["type"] == 0


@pytest.mark.parametrize("value", OFF)
def test_find_and_replace_leaves_out_a_side(client, col, value):
    params = {"modelName": "Basic", "findText": "Front", "replaceText": "Back", "front": value}
    reply = rpc(client, "findAndReplaceInModels", **params, back=False, css=False)
    assert reply == {"result": 0, "error": None}
    assert col.models.by_name("Basic")["tmpls"][0]["qfmt"] == "{{Front}}"


@pytest.mark.parametrize("value", OFF)
def test_latest_intervals_only(client, note, value):
    [card] = note.card_ids()
    assert rpc(client, "getIntervals", cards=[card], complete=value)["result"] == [0]


@pytest.mark.parametrize("value", ["true", "1", 1])
def test_allow_duplicate_takes_the_same_values(client, note, value):
    spec = {"deckName": "Default", "modelName": "Basic", "fields": {"Front": "front"}}
    reply = rpc(client, "addNote", note={**spec, "options": {"allowDuplicate": value}})
    assert reply["error"] is None
