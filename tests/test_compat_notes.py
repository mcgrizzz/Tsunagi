import base64
import contextlib
import os
import unicodedata

import pytest

from tsunagi.shared.compat_errors import (
    ACTION_FAILED,
    DECK_NOT_FOUND,
    MODEL_NOT_FOUND,
    NOTE_DUPLICATE,
    NOTE_EMPTY,
    NOTE_NOT_FOUND,
    NOTES_INFO_NO_INPUT,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"img"
B64 = base64.b64encode(PNG).decode()


def rpc(client, action, params=None, version=6):
    body = {"action": action, "version": version}
    if params is not None:
        body["params"] = params
    return client.post("/", json=body).json()


def note_spec(front="犬", back="dog", deck="Default", model="Basic", **extra):
    spec = {"deckName": deck, "modelName": model, "fields": {"Front": front, "Back": back}}
    spec.update(extra)
    return spec


class TestAddNote:
    def test_add_returns_id(self, client):
        resp = rpc(client, "addNote", {"note": note_spec()})
        assert resp["error"] is None
        assert isinstance(resp["result"], int)

    def test_bare_result_without_version(self, client):
        # Yomitan sends version 2
        body = client.post("/", json={"action": "addNote", "params": {"note": note_spec()}}).json()
        assert isinstance(body, int)

    def test_fields_are_case_insensitive(self, client):
        # createNote matches field names case-insensitively
        resp = rpc(
            client,
            "addNote",
            {
                "note": {
                    "deckName": "Default",
                    "modelName": "Basic",
                    "fields": {"front": "犬", "BACK": "dog"},
                }
            },
        )
        nid = resp["result"]
        info = rpc(client, "notesInfo", {"notes": [nid]})["result"][0]
        assert info["fields"]["Front"]["value"] == "犬"
        assert info["fields"]["Back"]["value"] == "dog"

    def test_unknown_field_is_dropped_not_an_error(self, client):
        resp = rpc(
            client,
            "addNote",
            {"note": note_spec(**{"fields": {"Front": "犬", "Nonexistent": "x"}})},
        )
        assert resp["error"] is None

    def test_unknown_model(self, client):
        resp = rpc(client, "addNote", {"note": note_spec(model="Nope")})
        assert resp["error"] == MODEL_NOT_FOUND.format("Nope")

    def test_unknown_deck(self, client):
        resp = rpc(client, "addNote", {"note": note_spec(deck="Nope")})
        assert resp["error"] == DECK_NOT_FOUND.format("Nope")

    def test_tags_round_trip(self, client):
        nid = rpc(client, "addNote", {"note": note_spec(tags=["vocab", "jp"])})["result"]
        info = rpc(client, "notesInfo", {"notes": [nid]})["result"][0]
        # Anki canonifies a note's tags on save, which sorts them.
        assert info["tags"] == ["jp", "vocab"]


class TestAddNotes:
    def test_all_valid(self, client):
        resp = rpc(client, "addNotes", {"notes": [note_spec("犬"), note_spec("猫")]})
        assert len(resp["result"]) == 2

    def test_rollback_on_any_failure(self, client):
        # AnkiConnect is all-or-nothing; its stale GitHub mirror returned
        # [id, None] instead.
        resp = rpc(client, "addNotes", {"notes": [note_spec("鳥"), note_spec(model="Nope")]})
        assert resp["result"] is None
        assert MODEL_NOT_FOUND.format("Nope") in resp["error"]
        assert rpc(client, "findNotes", {"query": "鳥"})["result"] == []


class TestCanAddNotes:
    def test_new_note_can_be_added(self, client):
        assert rpc(client, "canAddNotes", {"notes": [note_spec()]})["result"] == [True]

    def test_duplicate_cannot(self, client):
        rpc(client, "addNote", {"note": note_spec()})
        assert rpc(client, "canAddNotes", {"notes": [note_spec()]})["result"] == [False]

    def test_error_detail_success_has_no_error_key(self, client):
        (res,) = rpc(client, "canAddNotesWithErrorDetail", {"notes": [note_spec()]})["result"]
        assert res == {"canAdd": True}

    def test_error_detail_duplicate_string_is_exact(self, client):
        # Yomitan substring-matches this to show "already added"
        rpc(client, "addNote", {"note": note_spec()})
        (res,) = rpc(client, "canAddNotesWithErrorDetail", {"notes": [note_spec()]})["result"]
        assert res == {"canAdd": False, "error": NOTE_DUPLICATE}

    def test_empty_first_field(self, client):
        (res,) = rpc(client, "canAddNotesWithErrorDetail", {"notes": [note_spec(front="")]})[
            "result"
        ]
        assert res["error"] == NOTE_EMPTY

    def test_result_length_always_matches_input(self, client):
        notes = [note_spec(), note_spec(model="Nope"), note_spec(front="")]
        assert len(rpc(client, "canAddNotes", {"notes": notes})["result"]) == 3

    def test_check_writes_nothing(self, client, col):
        before = col.note_count()
        rpc(client, "canAddNotes", {"notes": [note_spec()]})
        assert col.note_count() == before


class TestDuplicateScope:
    @pytest.fixture()
    def scoped(self, client):
        rpc(client, "createDeck", {"deck": "JP::Verbs"})
        rpc(client, "createDeck", {"deck": "Other"})
        rpc(client, "addNote", {"note": note_spec(deck="JP::Verbs")})
        return client

    def can_add(self, client, **kw):
        return rpc(client, "canAddNotes", {"notes": [note_spec(**kw)]})["result"][0]

    def test_default_scope_is_collection_wide(self, scoped):
        assert self.can_add(scoped, deck="Other") is False

    def test_deck_scope_matches_in_same_deck(self, scoped):
        assert self.can_add(scoped, deck="JP::Verbs", options={"duplicateScope": "deck"}) is False

    def test_deck_scope_ignores_other_decks(self, scoped):
        assert self.can_add(scoped, deck="Other", options={"duplicateScope": "deck"}) is True

    def test_check_children(self, scoped):
        opts = {"duplicateScope": "deck", "duplicateScopeOptions": {"checkChildren": True}}
        assert self.can_add(scoped, deck="JP", options=opts) is False
        opts_no_children = {"duplicateScope": "deck"}
        assert self.can_add(scoped, deck="JP", options=opts_no_children) is True

    def test_scope_deck_name_overrides_note_deck(self, scoped):
        opts = {"duplicateScope": "deck", "duplicateScopeOptions": {"deckName": "JP::Verbs"}}
        assert self.can_add(scoped, deck="Other", options=opts) is False

    def test_invalid_scope_deck_is_not_a_duplicate(self, scoped):
        opts = {"duplicateScope": "deck", "duplicateScopeOptions": {"deckName": "NoSuchDeck"}}
        assert self.can_add(scoped, deck="JP::Verbs", options=opts) is True

    def test_html_only_field_is_empty_in_default_branch(self, client):
        (res,) = rpc(client, "canAddNotesWithErrorDetail", {"notes": [note_spec(front="<br>")]})[
            "result"
        ]
        assert res["error"] == NOTE_EMPTY

    def test_html_only_field_is_not_empty_in_manual_branch(self, client):
        opts = {"duplicateScope": "deck", "duplicateScopeOptions": {"checkAllModels": True}}
        assert self.can_add(client, front="<br>", options=opts) is True

    def test_check_all_models_crosses_notetypes(self, client):
        rpc(client, "createDeck", {"deck": "X"})
        rpc(
            client,
            "addNote",
            {"note": {"deckName": "X", "modelName": "Cloze", "fields": {"Text": "{{c1::犬}}"}}},
        )
        same = {"duplicateScope": "deck", "duplicateScopeOptions": {"checkAllModels": True}}
        assert self.can_add(client, front="{{c1::犬}}", deck="X", options=same) is False
        diff = {"duplicateScope": "deck", "duplicateScopeOptions": {"checkAllModels": False}}
        assert self.can_add(client, front="{{c1::犬}}", deck="X", options=diff) is True

    @pytest.mark.parametrize(
        "options,name",
        [
            ({"allowDuplicate": 2}, "allowDuplicate"),
            (
                {"duplicateScopeOptions": {"checkChildren": "yes"}},
                "duplicateScopeOptions.checkChildren",
            ),
            (
                {"duplicateScopeOptions": {"checkAllModels": []}},
                "duplicateScopeOptions.checkAllModels",
            ),
        ],
    )
    def test_non_bool_options_rejected(self, client, options, name):
        (res,) = rpc(client, "canAddNotesWithErrorDetail", {"notes": [note_spec(options=options)]})[
            "result"
        ]
        assert res["error"] == f'option parameter "{name}" must be boolean'

    def test_allow_duplicate_permits(self, client):
        rpc(client, "addNote", {"note": note_spec()})
        resp = rpc(client, "addNote", {"note": note_spec(options={"allowDuplicate": True})})
        assert resp["error"] is None


class TestUpdateNoteFields:
    def test_updates_named_fields_only(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        rpc(client, "updateNoteFields", {"note": {"id": nid, "fields": {"Back": "hound"}}})
        info = rpc(client, "notesInfo", {"notes": [nid]})["result"][0]
        assert info["fields"]["Front"]["value"] == "犬"
        assert info["fields"]["Back"]["value"] == "hound"

    def test_is_exact_case_unlike_add(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        rpc(client, "updateNoteFields", {"note": {"id": nid, "fields": {"back": "nope"}}})
        info = rpc(client, "notesInfo", {"notes": [nid]})["result"][0]
        assert info["fields"]["Back"]["value"] == "dog"

    def test_returns_null(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        resp = rpc(client, "updateNoteFields", {"note": {"id": nid, "fields": {"Back": "x"}}})
        assert resp == {"result": None, "error": None}

    def test_missing_note(self, client):
        resp = rpc(client, "updateNoteFields", {"note": {"id": 999999, "fields": {"Back": "x"}}})
        assert resp["error"] == NOTE_NOT_FOUND.format(999999)

    def test_attaches_audio_to_existing_note(self, client, col):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        resp = rpc(
            client,
            "updateNoteFields",
            {
                "note": {
                    "id": nid,
                    "fields": {"Back": "dog"},
                    "audio": {"filename": "word.mp3", "data": B64, "fields": ["Back"]},
                }
            },
        )
        assert resp == {"result": None, "error": None}
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["fields"]["Back"]["value"] == "dog[sound:word.mp3]"
        assert col.media.have("word.mp3")

    def test_attaches_picture_to_existing_note(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        rpc(
            client,
            "updateNoteFields",
            {
                "note": {
                    "id": nid,
                    "fields": {},
                    "picture": {"filename": "pic.png", "data": B64, "fields": ["Back"]},
                }
            },
        )
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["fields"]["Back"]["value"].endswith('<img src="pic.png">')


class TestNotesInfo:
    def test_exact_key_set(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert set(info) == {"noteId", "profile", "tags", "fields", "modelName", "mod", "cards"}

    def test_fields_are_a_map_with_order(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["fields"] == {
            "Front": {"value": "犬", "order": 0},
            "Back": {"value": "dog", "order": 1},
        }

    def test_missing_note_is_empty_dict(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        result = rpc(client, "notesInfo", {"notes": [nid, 999999]})["result"]
        assert result[1] == {}  # not null - Yomitan relies on this
        assert result[0]["noteId"] == nid

    def test_query_form(self, client):
        rpc(client, "addNote", {"note": note_spec()})
        assert len(rpc(client, "notesInfo", {"query": "犬"})["result"]) == 1

    def test_requires_notes_or_query(self, client):
        assert rpc(client, "notesInfo", {})["error"] == NOTES_INFO_NO_INPUT

    def test_cards_are_ints(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["cards"] and all(isinstance(c, int) for c in info["cards"])


class TestFindAndDeleteNotes:
    def test_find_without_query_is_empty(self, client):
        assert rpc(client, "findNotes", {})["result"] == []

    def test_find_returns_ints(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        assert rpc(client, "findNotes", {"query": "犬"})["result"] == [nid]

    def test_delete(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        assert rpc(client, "deleteNotes", {"notes": [nid]}) == {"result": None, "error": None}
        assert rpc(client, "findNotes", {"query": "犬"})["result"] == []


class TestTags:
    """asbplayer calls addTags right after updateNoteFields when tags are set."""

    def test_add_tags(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        assert rpc(client, "addTags", {"notes": [nid], "tags": "mined asbplayer"}) == {
            "result": None,
            "error": None,
        }
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["tags"] == ["asbplayer", "mined"]  # Anki sorts on save

    def test_add_tags_is_idempotent(self, client):
        nid = rpc(client, "addNote", {"note": note_spec(tags=["mined"])})["result"]
        rpc(client, "addTags", {"notes": [nid], "tags": "mined"})
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["tags"] == ["mined"]

    def test_remove_tags(self, client):
        nid = rpc(client, "addNote", {"note": note_spec(tags=["a", "b"])})["result"]
        rpc(client, "removeTags", {"notes": [nid], "tags": "a"})
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["tags"] == ["b"]

    def test_get_tags(self, client):
        rpc(client, "addNote", {"note": note_spec(front="犬", tags=["vocab"])})
        rpc(client, "addNote", {"note": note_spec(front="猫", tags=["verb"])})
        assert rpc(client, "getTags", {})["result"] == ["verb", "vocab"]

    def test_notes_mod_time(self, client):
        nid = rpc(client, "addNote", {"note": note_spec()})["result"]
        (entry,) = rpc(client, "notesModTime", {"notes": [nid]})["result"]
        assert entry["noteId"] == nid
        assert isinstance(entry["mod"], int)


class TestNoteMedia:
    def test_picture_appends_img_markup(self, client):
        nid = rpc(
            client,
            "addNote",
            {"note": note_spec(picture={"filename": "dog.png", "data": B64, "fields": ["Back"]})},
        )["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["fields"]["Back"]["value"].endswith('<img src="dog.png">')
        assert info["fields"]["Back"]["value"].startswith("dog")

    def test_audio_and_video_use_sound_markup(self, client):
        nid = rpc(
            client,
            "addNote",
            {
                "note": note_spec(
                    audio={"filename": "a.mp3", "data": B64, "fields": ["Back"]},
                    video={"filename": "v.mp4", "data": B64, "fields": ["Back"]},
                )
            },
        )["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        value = info["fields"]["Back"]["value"]
        assert "[sound:a.mp3]" in value and "[sound:v.mp4]" in value

    def test_list_form_and_null_entries(self, client):
        resp = rpc(
            client,
            "addNote",
            {
                "note": note_spec(
                    picture=[{"filename": "a.png", "data": B64, "fields": ["Back"]}, None]
                )
            },
        )
        assert resp["error"] is None

    def test_fields_optional_stores_without_markup(self, client, col):
        nid = rpc(
            client, "addNote", {"note": note_spec(picture={"filename": "solo.png", "data": B64})}
        )["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert "<img" not in info["fields"]["Back"]["value"]
        assert col.media.have("solo.png")

    def test_unknown_target_field_is_skipped(self, client):
        resp = rpc(
            client,
            "addNote",
            {
                "note": note_spec(
                    picture={"filename": "a.png", "data": B64, "fields": ["Nonexistent"]}
                )
            },
        )
        assert resp["error"] is None

    def test_markup_uses_stored_name_after_rename(self, client):
        rpc(client, "storeMediaFile", {"filename": "dup.png", "data": B64})
        other = base64.b64encode(b"totally different").decode()
        nid = rpc(
            client,
            "addNote",
            {"note": note_spec(picture={"filename": "dup.png", "data": other, "fields": ["Back"]})},
        )["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert '<img src="dup.png">' not in info["fields"]["Back"]["value"]
        assert "<img src=" in info["fields"]["Back"]["value"]

    def test_media_failure_appends_escaped_error_and_still_creates(self, client):
        nid = rpc(
            client,
            "addNote",
            {
                "note": note_spec(
                    picture={"filename": "bad.png", "data": "not base64!!", "fields": ["Back"]}
                )
            },
        )["result"]
        (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
        assert info["fields"]["Back"]["value"] != "dog"
        assert "<" not in info["fields"]["Back"]["value"].replace("&lt;", "")

    def test_media_failure_without_fields_matches_upstream_error(self, client):
        resp = rpc(
            client,
            "addNote",
            {
                "note": note_spec(
                    front="独自", picture={"filename": "bad.png", "data": "not base64!!"}
                )
            },
        )
        assert resp == {"result": None, "error": "'fields'"}
        assert rpc(client, "findNotes", {"query": "独自"}) == {"result": [], "error": None}

    def test_media_is_attached_before_duplicate_check(self, client):
        rpc(client, "addNote", {"note": note_spec()})
        resp = rpc(
            client,
            "addNote",
            {"note": note_spec(picture={"filename": "x.png", "data": B64, "fields": ["Front"]})},
        )
        assert resp["error"] is None


def put_media(col, name, content):
    with open(os.path.join(col.media.dir(), name), "wb") as fh:
        fh.write(content)


def media_files(col):
    found = {}
    for name in os.listdir(col.media.dir()):
        with open(os.path.join(col.media.dir(), name), "rb") as fh:
            found[name] = fh.read()
    return found


def send_replacing(client, name, content, in_note=False):
    """The stored name, or the error."""
    media = {"filename": name, "data": base64.b64encode(content).decode()}
    if not in_note:
        answer = rpc(client, "storeMediaFile", media)
        return answer["error"] or answer["result"]
    picture = {**media, "fields": ["Back"], "deleteExisting": True}
    note = {**note_spec(front=content.decode(), back=""), "picture": picture}
    nid = rpc(client, "addNote", {"note": note})["result"]
    (info,) = rpc(client, "notesInfo", {"notes": [nid]})["result"]
    back = info["fields"]["Back"]["value"]
    return back[len('<img src="') : -len('">')] if back.startswith("<img") else back


class TestMediaActions:
    def test_store_and_retrieve_round_trip(self, client):
        assert (
            rpc(client, "storeMediaFile", {"filename": "a.png", "data": B64})["result"] == "a.png"
        )
        got = rpc(client, "retrieveMediaFile", {"filename": "a.png"})["result"]
        assert base64.b64decode(got) == PNG

    def test_store_requires_a_source(self, client):
        resp = rpc(client, "storeMediaFile", {"filename": "a.png"})
        assert "data" in resp["error"] and "url" in resp["error"]

    def test_a_path_is_read_for_programs_but_not_web_pages(self, client, col, tmp_path):
        # Obsidian_to_Anki stores media by path, JL adds pictures by path
        source = tmp_path / "local.png"
        source.write_bytes(PNG)
        note = {
            **note_spec(front="jl"),
            "picture": [{"filename": "p.png", "path": str(source), "fields": ["Back"]}],
        }
        assert (
            rpc(client, "storeMediaFile", {"filename": "o2a.png", "path": str(source)})["result"]
            == "o2a.png"
        )
        assert rpc(client, "addNote", {"note": note})["error"] is None
        assert col.media.have("o2a.png") and col.media.have("p.png")
        page = client.post(
            "/",
            json={
                "action": "storeMediaFile",
                "version": 6,
                "params": {"filename": "page.png", "path": str(source)},
            },
            headers={"Origin": "http://localhost"},
        ).json()
        assert page["result"] is None and "does not allow local_files" in page["error"]
        assert not col.media.have("page.png")

    def test_skip_hash_match_returns_null_and_writes_nothing(self, client, col):
        import hashlib

        digest = hashlib.md5(PNG).hexdigest()
        resp = rpc(client, "storeMediaFile", {"filename": "a.png", "data": B64, "skipHash": digest})
        assert resp == {"result": None, "error": None}
        assert not col.media.have("a.png")

    def test_skip_hash_mismatch_stores(self, client):
        resp = rpc(
            client, "storeMediaFile", {"filename": "a.png", "data": B64, "skipHash": "0" * 32}
        )
        assert resp["result"] == "a.png"

    def test_delete_existing_false_renames_on_collision(self, client):
        rpc(client, "storeMediaFile", {"filename": "a.png", "data": B64})
        other = base64.b64encode(b"different").decode()
        resp = rpc(
            client, "storeMediaFile", {"filename": "a.png", "data": other, "deleteExisting": False}
        )
        assert resp["result"] != "a.png"

    @pytest.mark.parametrize(
        "name,stored",
        [
            # Anki's legacy writeData: the name's last path part (os.path.basename), then
            # write_data strips what it can't store (rslib media/files.rs normalize_filename)
            # and lowercases a new name. Game Sentence Miner sends full paths.
            ("sub/dir/gsm.png", "gsm.png"),
            ("C:\\Users\\me\\shot.png", "shot.png" if os.name == "nt" else "cusersmeshot.png"),
            ("a:b.png", "ab.png"),
            ("CON.png", "con_.png"),
            ("a..b.png", "a..b.png"),
            ("trail.png ", "trail.png _"),
        ],
    )
    def test_store_normalizes_names_as_anki_does(self, client, col, name, stored):
        assert rpc(client, "storeMediaFile", {"filename": name, "data": B64}) == {
            "result": stored,
            "error": None,
        }
        assert col.media.have(stored)

    @pytest.mark.parametrize("in_note", [False, True])
    def test_resent_media_replaces_the_file_notes_use(self, client, col, in_note):
        name = "Pasted image 1.png"
        put_media(col, name, b"old")
        user = rpc(client, "addNote", {"note": note_spec(back=f'<img src="{name}">')})["result"]
        for content in (b"new", b"newer"):
            assert send_replacing(client, name, content, in_note) == name
            assert media_files(col) == {name: content}
        assert name in col.get_note(user)["Back"]
        report = col.media.check()
        assert not report.missing and not report.unused and "Renamed" not in report.report

    @pytest.mark.parametrize("in_note", [False, True])
    def test_resent_new_mixed_case_name_leaves_one_file(self, client, col, in_note):
        for content in (b"first", b"second"):
            assert send_replacing(client, "Mixed Case.PNG", content, in_note) == "mixed case.png"
        assert media_files(col) == {"mixed case.png": b"second"}

    @pytest.mark.parametrize("in_note", [False, True])
    def test_a_name_with_dots_is_replaced(self, client, col, in_note):
        for content in (b"first", b"second"):
            assert send_replacing(client, "Wait... what.mp3", content, in_note) == (
                "wait... what.mp3"
            )
        assert media_files(col) == {"wait... what.mp3": b"second"}

    def test_only_the_file_with_the_exact_name_is_replaced(self, client, col):
        put_media(col, "Shot.png", b"mixed")
        put_media(col, "shot.png", b"lower")
        if len(media_files(col)) < 2:
            pytest.skip("this file system ignores case")
        assert send_replacing(client, "Shot.png", b"new") == "Shot.png"
        assert media_files(col) == {"Shot.png": b"new", "shot.png": b"lower"}
        assert send_replacing(client, "SHOT.png", b"newer") == "shot.png"
        assert media_files(col) == {"Shot.png": b"new", "shot.png": b"newer"}

    @pytest.mark.parametrize(
        "stored,sent,replaced",
        [
            ("mixed.png", "Mixed.png", "mixed.png"),
            ("Mixed.png", "Mixed.png", "Mixed.png"),
            ("Mixed.png", "mixed.png", "mixed.png"),
            ("E\u0301.png", "\u00c9.png", "\u00c9.png"),
            ("e\u0301.png", "\u00c9.png", "\u00e9.png"),
        ],
    )
    def test_the_name_replaced_where_the_file_system_ignores_case(
        self, col, monkeypatch, stored, sent, replaced
    ):
        from tsunagi.adapters.anki import media

        def found(path):
            return unicodedata.normalize("NFC", os.path.basename(path)).lower() == replaced.lower()

        put_media(col, stored, b"old")
        monkeypatch.setattr(media.os.path, "isfile", found)
        monkeypatch.setattr(media.os.path, "lexists", found)
        assert media._name_to_replace(col, sent) == replaced

    def test_a_folder_is_never_replaced(self, client, col):
        os.mkdir(os.path.join(col.media.dir(), "A.png"))
        put_media(col, "a.png", b"old")
        assert send_replacing(client, "A.png", b"new") == "a.png"
        assert os.path.isdir(os.path.join(col.media.dir(), "A.png"))
        with open(os.path.join(col.media.dir(), "a.png"), "rb") as fh:
            assert fh.read() == b"new"

    def test_a_replaced_file_syncs_as_its_new_content(self, client, col):
        import hashlib
        import sqlite3

        col.media.write_data("shot.png", b"old")
        assert send_replacing(client, "shot.png", b"new") == "shot.png"
        with contextlib.closing(
            sqlite3.connect(os.path.join(os.path.dirname(col.media.dir()), "collection.media.db2"))
        ) as db:
            rows = db.execute("select fname, csum, dirty from media").fetchall()
        assert rows == [("shot.png", hashlib.sha1(b"new").hexdigest(), 1)]

    def test_the_replaced_file_is_in_ankis_trash(self, client, col):
        put_media(col, "Shot.png", b"old")
        send_replacing(client, "Shot.png", b"new")
        os.remove(os.path.join(col.media.dir(), "Shot.png"))
        col.media.restore_trash()
        assert media_files(col) == {"Shot.png": b"old"}

    @pytest.mark.parametrize("in_note", [False, True])
    def test_a_failed_write_keeps_the_old_file(self, client, col, monkeypatch, in_note):
        import builtins
        import errno

        put_media(col, "Shot.png", b"old")
        beside = sorted(os.listdir(os.path.dirname(col.media.dir())))
        real = builtins.open

        class FullDisk:
            def __init__(self, file):
                self.file = file

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.file.close()

            def write(self, data):
                self.file.write(data[:1])
                raise OSError(errno.ENOSPC, "No space left on device")

        def full(file, mode="r", *args, **kwargs):
            opened = real(file, mode, *args, **kwargs)
            return FullDisk(opened) if "x" in mode or "w" in mode else opened

        monkeypatch.setattr(builtins, "open", full)
        answer = send_replacing(client, "Shot.png", b"new", in_note)
        monkeypatch.undo()
        assert ("No space left" if in_note else ACTION_FAILED) in answer
        assert media_files(col) == {"Shot.png": b"old"}
        assert sorted(os.listdir(os.path.dirname(col.media.dir()))) == beside

    @pytest.mark.parametrize("in_note", [False, True])
    @pytest.mark.parametrize("content", [b"keep", None])
    @pytest.mark.parametrize("sent", ["link.png", "LINK.png"])
    def test_a_link_out_of_the_media_folder_is_not_followed(
        self, client, col, in_note, content, sent
    ):
        outside = os.path.join(os.path.dirname(col.media.dir()), "outside.png")
        if content is not None:
            with open(outside, "wb") as fh:
                fh.write(content)
        os.symlink(outside, os.path.join(col.media.dir(), "link.png"))
        assert "escapes the media folder" in send_replacing(client, sent, b"new", in_note)
        if content is None:
            assert not os.path.exists(outside)
        else:
            with open(outside, "rb") as fh:
                assert fh.read() == content

    def test_note_media_names_are_basenames_too(self, client, col):
        note = {
            **note_spec(front="gsm"),
            "picture": [{"data": B64, "filename": "GSM/shot.png", "fields": ["Back"]}],
        }
        nid = rpc(client, "addNote", {"note": note})["result"]
        assert col.get_note(nid)["Back"] == 'dog<img src="shot.png">'

    def test_store_never_deletes_outside_the_media_folder(self, client, col):
        outside = os.path.join(os.path.dirname(col.media.dir()), "outside.png")
        with open(outside, "wb") as fh:
            fh.write(b"keep")
        resp = rpc(client, "storeMediaFile", {"filename": "../outside.png", "data": B64})
        assert resp == {"result": "outside.png", "error": None}
        assert col.media.have("outside.png")
        with open(outside, "rb") as fh:
            assert fh.read() == b"keep"

    def test_retrieve_missing_is_false(self, client):
        assert rpc(client, "retrieveMediaFile", {"filename": "nope.png"})["result"] is False

    def test_retrieve_strips_path_traversal(self, client):
        assert rpc(client, "retrieveMediaFile", {"filename": "../../secret.txt"})["result"] is False

    def test_get_media_files_names(self, client):
        rpc(client, "storeMediaFile", {"filename": "a.png", "data": B64})
        rpc(client, "storeMediaFile", {"filename": "b.mp3", "data": B64})
        assert rpc(client, "getMediaFilesNames", {})["result"] == ["a.png", "b.mp3"]
        assert rpc(client, "getMediaFilesNames", {"pattern": "*.mp3"})["result"] == ["b.mp3"]

    @pytest.mark.parametrize("ignore_case", [False, True])
    def test_media_file_names_by_name_answer_as_the_listing(
        self, client, col, monkeypatch, ignore_case
    ):
        import fnmatch

        from tsunagi.adapters.anki import media

        monkeypatch.setattr(media, "_NAMES_IGNORE_CASE", ignore_case)
        for name in ("a.png", "b.mp3"):
            rpc(client, "storeMediaFile", {"filename": name, "data": B64})
        folder = col.media.dir()
        os.mkdir(os.path.join(folder, "sub"))
        os.symlink(os.path.join(folder, "a.png"), os.path.join(folder, "link.png"))
        listed = []
        real = media.list_media
        monkeypatch.setattr(media, "list_media", lambda: listed.append(1) or real())
        for pattern in (
            "a.png",
            "A.PNG",
            "nope.png",
            "sub",
            "link.png",
            "../a.png",
            "sub/a.png",
            "",
            ".",
            "..",
        ):
            expected = sorted(n for n, _s, _m in real() if fnmatch.fnmatch(n, pattern))
            assert rpc(client, "getMediaFilesNames", {"pattern": pattern})["result"] == expected, (
                pattern
            )
        listed.clear()
        assert rpc(client, "getMediaFilesNames", {"pattern": "nope.png"})["result"] == []
        assert listed == []
        if ignore_case:
            assert rpc(client, "getMediaFilesNames", {"pattern": "a.png"})["result"] == ["a.png"]
            assert listed == []

    def test_delete_media_file(self, client, col):
        rpc(client, "storeMediaFile", {"filename": "a.png", "data": B64})
        assert rpc(client, "deleteMediaFile", {"filename": "a.png"}) == {
            "result": None,
            "error": None,
        }
        assert not col.media.have("a.png")
