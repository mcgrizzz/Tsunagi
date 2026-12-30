"""Anki Miner: PyQt app (and command line) that mines words from anime subtitles into Anki notes.

Every call goes through anki_miner/services/_ankiconnect.py: post_action posts
{action, version: 6, params} (params {} when none) with requests.post(json=...),
a fresh connection each time; post_multi posts multi with version 6 on each
sub-action. A non-2xx status, a body that isn't a JSON object, or a truthy
error is a failure; otherwise result is used. A multi's items are read as
{result, error} (or a bare value).

The API key: the user writes it into the URL, http://127.0.0.1:8765/?key=SECRET
(split_ankiconnect_url). It is taken out of the URL (other query parameters
are kept) and sent as "key" in the body, and in post_multi on every sub-action
too; an empty ?key= sends no key. Anki never sees it in the URL. Without one
the envelope is version 6, no key.

Card media: when Anki can read a folder of the app's files (a multi of
storeMediaFile by path, tried once per folder), its screenshots and audio go
inside addNotes as note-level picture/audio entries by absolute path (either key
left out when the note has no such file); otherwise they are stored first,
storeMediaFile by path in a multi, inline data for the files Anki couldn't
read, and the fields name them. Dictionary images are stored with
deleteExisting false, and not sent when Anki's media folder (getMediaDirPath,
a local Anki only) already holds the same bytes.
"""

from clients.support import NOTE

# A note as build_note makes it (anki_note_builder.py): mapped fields, empty ones kept
# ("" for an unfilled definition, furigana or media field), tags from anki_tags
# (default "auto-mined"), no options unless duplicates are allowed.
MINED = {**NOTE, "fields": {str: (str, "")}}
# _attach_card_media: the screenshot and the sentence audio, read by Anki from their paths.
BY_PATH = [{"fields": [str], "filename": str, "path": str}]
WITH_MEDIA = {**MINED, "audio": BY_PATH, "picture": BY_PATH}
WITH_PICTURE = {**MINED, "picture": BY_PATH}
WITH_AUDIO = {**MINED, "audio": BY_PATH}
# Words admitted against the scanned vocabulary, or judged on the word field.
ALLOW = {"allowDuplicate": True}
# Deck Builder (allow_duplicate_cards), and the Deck Filter's copies.
IN_DECK = {"allowDuplicate": True, "duplicateScope": "deck"}
# Every note create_cards_batch sends, by addNotes or, after an error, by addNote.
CARDS = [
    WITH_MEDIA,
    {**WITH_MEDIA, "options": ALLOW},
    {**WITH_MEDIA, "options": IN_DECK},
    WITH_PICTURE,
    {**WITH_PICTURE, "options": ALLOW},
    {**WITH_PICTURE, "options": IN_DECK},
    WITH_AUDIO,
    {**WITH_AUDIO, "options": ALLOW},
    {**WITH_AUDIO, "options": IN_DECK},
    # No note-level media: uploaded first, or none. IN_DECK is also the Deck
    # Filter's copy of another deck's note, tagged anki-miner::deckfilter.
    MINED,
    {**MINED, "options": ALLOW},
    {**MINED, "options": IN_DECK},
]
# _probe_duplicates: the word field alone (the note type's first field), allowDuplicate off.
PROBE = {**NOTE, "options": {"allowDuplicate": False}}

CLIENT = {
    "name": "Anki Miner",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Mines words from anime subtitles into cards",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": ["guiBrowse", "sync"],  # actions it sends that aren't checked
    "repo": "https://github.com/0xzerolight/anki_miner",
    "commit": "0275a46",
    "read": "2026-12-30",
    "files": [
        "anki_miner/services/_ankiconnect.py",
        "anki_miner/services/anki_service.py",
        "anki_miner/services/anki_note_builder.py",
        "anki_miner/services/anki_media_store.py",
        "anki_miner/services/audio_leveler.py",
        "anki_miner/services/card_backfiller.py",
        "anki_miner/services/deck_filter.py",
        "anki_miner/services/run_history.py",
        "anki_miner/services/validation_service.py",
        "anki_miner/services/reading/anki_deck_source.py",
        "anki_miner/gui/controllers/language_switch.py",
        "anki_miner/gui/workers/deck_builder_worker.py",
        "anki_miner/config/config.py",
    ],
    "uses": "requests.post, version 6, params always sent ({} when none); key from the URL's ?key=, sent in the body",
    "notes": (
        "Field names follow the user's settings (defaults Expression, Sentence, MainDefinition, "
        "Picture, SentenceAudio, ExpressionFurigana, SentenceFurigana); the cases use the seeded "
        "Basic note. Duplicates are found with canAddNotesWithErrorDetail by the substring "
        "'cannot create note because it is a duplicate' (canAddNotes twice after 'unsupported "
        "action'). An addNotes answered with an error is retried one note at a time with addNote. "
        "Media by path needs Anki on the same machine; otherwise it is uploaded inline. The error "
        "'Collection lifecycle operation is active.' (the rewritten AnkiConnect's, while it syncs) "
        "is waited out; Tsunagi never sends it. The Volume tool reads sentence audio back with "
        "retrieveMediaFile and stores the evened-out clips under the same names. "
        "gifs/ and scripts/ are developer tools, not covered."
    ),
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    # _add_note_alone: a batch's notes one at a time after addNotes answered an error
    # (mining and the Deck Filter).
    "addNote": ([{"note": n} for n in CARDS], ("result", "error")),
    # create_cards_batch in batches of 100, and the Deck Filter tool (add_notes_raw).
    "addNotes": ([{"notes": [n]} for n in CARDS], ("result", "error")),
    # Backfill marks the notes it changed: "anki-miner::backfill".
    "addTags": ([{"notes": [int], "tags": str}], ("error",)),
    # Only after canAddNotesWithErrorDetail answers "unsupported action": the two diffed.
    "canAddNotes": (
        [
            {"notes": [{**NOTE, "options": {"allowDuplicate": True}}]},
            {"notes": [{**NOTE, "options": {"allowDuplicate": False}}]},
            {"notes": [{**NOTE, "options": {"allowDuplicate": True, "duplicateScope": "deck"}}]},
            {"notes": [{**NOTE, "options": {"allowDuplicate": False, "duplicateScope": "deck"}}]},
        ],
        ("result", "error"),
    ),
    "canAddNotesWithErrorDetail": (
        [
            # The duplicate probe before each batch; the Deck Builder's keeps its deck scope.
            {"notes": [PROBE]},
            {"notes": [{**NOTE, "options": {"allowDuplicate": False, "duplicateScope": "deck"}}]},
            # _validate_notes_addible: admitted words checked with duplicates allowed.
            {"notes": [{**NOTE, "options": {"allowDuplicate": True}}]},
            # The same when the Deck Builder judges duplicates on a word field that isn't first.
            {"notes": [{**NOTE, "options": {"allowDuplicate": True, "duplicateScope": "deck"}}]},
            # _explain_null_slots: a run that created nothing asks why, whole notes without media.
            {"notes": [MINED]},
            {"notes": [{**MINED, "options": ALLOW}]},
            {"notes": [{**MINED, "options": IN_DECK}]},
        ],
        ("result[*].canAdd", "result[*].error", "error"),
    ),
    # Deck Builder: ensure_deck before adding.
    "createDeck": ([{"deck": str}], ("error",)),
    "deckNames": ([{}], ("result", "error")),
    # Deck Builder: its deck removed when nothing was added (findCards first).
    "deleteDecks": ([{"cardsToo": True, "decks": [str]}], ("error",)),
    # Undoing a run's notes (run_history.py).
    "deleteNotes": ([{"notes": [int]}], ("error",)),
    "findCards": ([{"query": str}], ("result", "error")),
    # 'deck:* -deck:"X" -is:suspended', 'note:"T" deck:"D" -deck:"D::*"', "nid:1,2 ...".
    "findNotes": ([{"query": str}], ("result", "error")),
    # The note cache: the profile names the cache's scope.
    "getActiveProfile": ([{}], ("result", "error")),
    # Reading an Anki deck as a text source (anki_deck_source.py), and asked once
    # per run before dictionary images are sent (anki_media_store.py).
    "getMediaDirPath": ([{}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "modelNamesAndIds": ([{}], ("result", "error")),
    # Card media (storeMediaFile), backfill (updateNoteFields), note cache (modelFieldNames),
    # the Volume tool's clips (retrieveMediaFile).
    "multi": (
        [
            {"actions": [{"action": "storeMediaFile", "version": int}]},
            {"actions": [{"action": "updateNoteFields", "version": int}]},
            {"actions": [{"action": "modelFieldNames", "version": int}]},
            {"actions": [{"action": "retrieveMediaFile", "version": int}]},
        ],
        ("result[*].result", "result[*].error", "error"),
    ),
    # Batches of 1000; a deleted note's {} is skipped.
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].fields.*.value",
            "result[*].tags",
            "error",
        ),
    ),
    # The note cache: a note is read again only when its mod changed.
    "notesModTime": ([{"notes": [int]}], ("result[*].noteId", "result[*].mod", "error")),
    # Volume tool, inside a multi: base64, or false for a file Anki doesn't have.
    "retrieveMediaFile": ([{"filename": str}], ("result", "error")),
    # Card media by path, then inline for what Anki couldn't read (the Volume tool's
    # clips too, replacing the file of the same name); dictionary images inline,
    # keeping an existing file. Content-addressed names, no folder.
    "storeMediaFile": (
        [
            {"filename": str, "path": str},
            {"data": str, "filename": str},
            {"data": str, "deleteExisting": False, "filename": str},
        ],
        ("result", "error"),
    ),
    # Card Backfill, in a multi or one note at a time after a failed multi.
    "updateNoteFields": ([{"note": {"fields": {str: str}, "id": int}}], ("error",)),
    # The connection check.
    "version": ([{}], ("result", "error")),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
