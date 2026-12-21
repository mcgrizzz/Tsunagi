"""Hachidori: fast Japanese pop-up dictionary browser extension; mines lookups into Anki notes.

Every call goes through extension/anki.js `createAnkiGateway().invoke`, run in
the service worker (and the duplicate index's worker): fetch POST {action,
version: 6, params, key only when set} with Content-Type application/json,
credentials omit, redirect error, a 10 s default abort (25 s for the index,
30 s for media), at most four requests in flight per URL. A `multi` rebuilds
each sub-action as {action, params, version: 6, key}. An answer must have
exactly the two keys result and error (each `multi` reply too), or the call
fails; a non-null error throws, explained by its text.
"""

from clients.support import NOTE

CLIENT = {
    "name": "Hachidori",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Fast Japanese pop-up dictionary extension; mines words",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": ["guiBrowse"],  # actions it sends that aren't checked
    "repo": "https://github.com/bee-san/hachidori",
    "commit": "6dc5039",
    "read": "2026-12-19",
    "files": [
        "extension/anki.js",
        "extension/anki-duplicates.js",
        "extension/anki-enrichment.js",
        "extension/anki-index.js",
        "extension/anki-index-worker.js",
        "extension/anki-media.js",
        "extension/anki-mining.js",
        "extension/anki-setup.js",
        "extension/anki-worker.js",
        "extension/background-requests.js",
        "extension/reader-options.js",
        "extension/word-highlight-note-types.js",
    ],
    "uses": (
        "fetch, Content-Type application/json, version 6, params always except one modelNamesAndIds "
        "(anki-duplicates.js, params left out); key only when configured; multi sub-actions carry "
        "version 6 and the key"
    ),
    "notes": (
        "Defaults: http://127.0.0.1:8765, deck Default, tag hachidori, duplicate scope 'model' "
        "(collection options, deckName null) and Prevent. Notes carry every field of the note type, "
        "empty where a template renders nothing; a deck scope sends checkChildren true and the deck. "
        "Duplicates come from its own word index (modelNamesAndIds, multi modelFieldNames, findNotes, "
        "notesInfo) and canAddNotesWithErrorDetail, falling back to canAddNotes on 'unsupported action'; "
        "a 'dupe:' search and cardsInfo when the index can't key the note type. Errors are matched by "
        "text: duplicate, empty, 'cannot create note for unknown reason' (cloze, explained from "
        "findModelsByName), 'close the affected editor before this api write' (the rewritten "
        "AnkiConnect's, which Tsunagi never sends). First-run setup (anki-setup.js) reads note types, "
        "findNotes mid:, findCards, getDecks and cardsToNotes. Screenshots and sentence audio go inline "
        "in addNote (scope 'model') or by storeMediaFile, checked with getMediaFilesNames, and are "
        "removed with deleteMediaFile when the note isn't written. guiBrowse (View in Anki) isn't "
        "covered. Its Anki add-on, Hachidori Relay (port 8771, sharing between browsers), isn't "
        "AnkiConnect. Not tested: benchmark/ and media/promo-video/ (developer scripts: version, "
        "requestPermission, createModel, addNotes...), not part of the extension."
    ),
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

# anki-duplicates.js ankiNoteOptions: scope 'model' and 'all' send collection, 'deck' the deck and its children.
COLLECTION = {"checkAllModels": False, "checkChildren": False, "deckName": None}
DECK = {"checkAllModels": False, "checkChildren": True, "deckName": str}


def options(allow, scope):
    return {
        "allowDuplicate": allow,
        "duplicateScope": "collection" if scope is COLLECTION else "deck",
        "duplicateScopeOptions": scope,
    }


# A rendered note: every field of the note type, empty where its template renders nothing.
FULL = {**NOTE, "fields": {str: (str, "")}}
# Inline media (anki-media.js attachAnkiAddMedia): the field is emptied and AnkiConnect adds the file to it.
MEDIA = [{"data": str, "deleteExisting": False, "fields": [str], "filename": str}]

# Every answer: exactly result and error (anki.js isEnvelope).
READS = ("~keys", "result", "error")

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            {"note": {**FULL, "options": options(False, COLLECTION)}},
            {"note": {**FULL, "options": options(True, COLLECTION)}},
            {"note": {**FULL, "options": options(False, DECK)}},
            {"note": {**FULL, "options": options(True, DECK)}},
            # Scope 'model': the screenshot (or GIF), and the sentence audio and pronunciation, inline.
            {"note": {**FULL, "options": options(False, COLLECTION), "picture": MEDIA}},
            {
                "note": {
                    **FULL,
                    "options": options(False, COLLECTION),
                    "audio": MEDIA,
                    "picture": MEDIA,
                }
            },
        ],
        READS,
    ),
    # The old-AnkiConnect fallback of both checks below: allowed, then not allowed, and Anki's add check.
    "canAddNotes": (
        [
            {"notes": [{**NOTE, "options": options(True, COLLECTION)}]},
            {"notes": [{**NOTE, "options": options(False, COLLECTION)}]},
            {"notes": [{**FULL, "options": options(True, COLLECTION)}]},
            {"notes": [{**FULL, "options": options(False, COLLECTION)}]},
            {"notes": [{**FULL, "options": options(True, DECK)}]},
            {"notes": [{**FULL, "options": options(False, DECK)}]},
        ],
        READS,
    ),
    "canAddNotesWithErrorDetail": (
        [
            # The popup's check in scope 'model': the first field only, duplicates not allowed.
            {"notes": [{**NOTE, "options": options(False, COLLECTION)}]},
            # Anki's own duplicate check (allowDuplicate false), and its add check (true).
            {"notes": [{**FULL, "options": options(False, COLLECTION)}]},
            {"notes": [{**FULL, "options": options(True, COLLECTION)}]},
            {"notes": [{**FULL, "options": options(False, DECK)}]},
            {"notes": [{**FULL, "options": options(True, DECK)}]},
        ],
        ("~keys", "result[*].canAdd", "result[*].error", "error"),
    ),
    "cardsInfo": ([{"cards": [int]}], ("~keys", "result[*].deckName", "result[*].note", "error")),
    "cardsToNotes": ([{"cards": [int]}], READS),
    "deckNames": ([{}], READS),
    # A captured file of a note that wasn't written; any failure is ignored.
    "deleteMediaFile": ([{"filename": str}], ()),
    "findCards": ([{"query": str}], READS),
    "findModelsByName": (
        [{"modelNames": [str]}],
        ("~keys", "result[0].type", "result[0].flds[*].name", "result[0].tmpls[0].qfmt", "error"),
    ),
    "findNotes": ([{"query": str}], READS),
    "getDecks": ([{"cards": [int]}], READS),
    "getMediaFilesNames": ([{"pattern": str}], READS),
    # discover("") reads the note types alone: its modelFieldNames answer isn't read.
    "modelFieldNames": ([{"modelName": str}, {"modelName": ""}], READS),
    "modelNames": ([{}], READS),
    "modelNamesAndIds": ([{}], READS),
    "multi": (
        [
            # Settings and every configuration check: decks, note types and the note type's fields.
            {
                "actions": [
                    {"action": "deckNames", "version": int},
                    {"action": "modelNames", "version": int},
                    {"action": "modelFieldNames", "version": int},
                ]
            },
            {"actions": [{"action": "modelFieldNames", "version": int}]},
            # A popup's words: the candidates and the mature ones in one round trip.
            {"actions": [{"action": "findNotes", "version": int}]},
            # Dictionary images placed inside a field's HTML.
            {"actions": [{"action": "storeMediaFile", "version": int}]},
        ],
        READS,
    ),
    "notesInfo": (
        [{"notes": [int]}],
        (
            "~keys",
            "result[*].noteId",
            "result[*].modelName",
            "result[*].fields.*.value",
            "result[*].cards",
            "error",
        ),
    ),
    "storeMediaFile": ([{"data": str, "deleteExisting": False, "filename": str}], READS),
    # Overwrite and the pronunciation added after the note: only the changed fields. Its answer must be null.
    "updateNoteFields": (
        [
            {"note": {"fields": {str: str}, "id": int}},
            {"note": {"fields": {str: (str, "")}, "id": int}},
        ],
        READS,
    ),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "multi discover, note types alone (Hachidori)": "discover(\"\") doesn't read modelFieldNames' answer, only the note types",
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
