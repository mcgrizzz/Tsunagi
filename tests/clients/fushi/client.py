"""Fushi: immersion suite (EPUB reader, video subtitles, audiobook sync); mines words into Anki.

Every legacy call goes through packages/fushi_anki/lib/src/ankiconnect/ankiconnect_service.dart
`_request`: package:http POST {action, version: 6, params (left out when
null), key (only when set)} to http(s)://host:port (localhost:8765 by default),
Content-Type application/json and Connection: close, a 10 s timeout (5 minutes
for media dedup and reordering new cards). A status other than 200, a body
that isn't JSON or lacks `result` or `error`, or a non-null `error` throws;
otherwise `result` is returned. `multi` sub-actions each carry version 6 (and
the key). AnkiConnectRepository is its only caller. Its own AnkiConnect-
compatible server (packages/fushi_engine/lib/srs/ankiconnect/, for Yomitan and
asbplayer) and the AnkiDroid backend aren't covered.
"""

from clients.support import NOTE

CLIENT = {
    "name": "Fushi",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Immersion suite: EPUB reader, video subtitles, audiobook sync; mines words",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "note": "Reordering new cards by frequency uses AnkiConnect's newer /api/v1, which Tsunagi doesn't "
    "serve: Fushi greys that option out, as it does with AnkiConnect before /api/v1.",
    "untested": ["guiBrowse"],  # actions it sends that aren't checked
    "repo": "https://github.com/hajisensai/Fushi",
    "commit": "6e340d9",
    "read": "2027-01-01",
    "files": [
        "packages/fushi_anki/lib/src/ankiconnect/ankiconnect_service.dart",
        "packages/fushi_anki/lib/src/ankiconnect/ankiconnect_repository.dart",
        "packages/fushi_anki/lib/src/main_definition_swap.dart",
        "packages/fushi_anki/lib/src/mined_note_overwrite.dart",
    ],
    # Not its AnkiConnect client (packages/fushi_anki/): the app's calls to its own repository and store, its
    # AnkiConnect-compatible server and engine, the AnkiDroid backend and bridge, native code and CI.
    "skip": [
        "fushi/",
        "packages/fushi_engine/",
        "packages/fushi_server/",
        "packages/fushi_srs/",
        "native/",
        "ci/",
        "packages/fushi_anki/lib/src/ankidroid/",
    ],
    "uses": "package:http, default branch develop; version 6, params left out when null, key only when set; "
    "Connection: close on every request",
    "notes": (
        "A note handle is (collection, noteId), the collection being host:port/profile from "
        "getActiveProfile (an 'unsupported action' error means no profile); it asks before addNote and "
        "before each notesInfo, updateNoteFields, addTags, deleteNotes or guiBrowse on a stored note. "
        "Reordering new cards asks POST /api/v1 (JSON-RPC 2.0, Authorization: Bearer <key> when a key "
        "is set) for api.describe, then sends batches of scheduling.repositionNewCards there; any status "
        "but 200, 401 or 403 (Tsunagi's 404) means unsupported, and it never falls back to "
        "setSpecificValueOfCard. When its own review module (and so its compatible server) is on, it "
        "first sends fushiIdentify, without params or key, and takes any answer but its own instance id "
        "as 'not itself'. Its connection check tells a rejected key by version's exact 'valid api key must "
        "be provided'. Duplicates are asked with canAddNotesWithErrorDetail (the first field only, "
        "checkAllModels true, 'deck root' scope as the root deck's name), up to 100 waiting checks "
        "in one request, and found by the exact 'cannot create note because it is a duplicate'; on "
        "'unsupported action' it falls back to findNotes on the first field. A card's media are "
        "asked about and stored in multi when there are two files or more; refreshing the settings "
        "reads deckNamesAndIds, modelNamesAndIds and every note type's fields in multi. An "
        "'unsupported action' answer to multi itself makes it send the actions one by one. "
        "Overwriting a card reads notesInfo, adds the tags, then sends every field (unmapped ones "
        "empty). Writing a note's fields with an NSFW cover adds that tag first. Swapping a made "
        "card's main definition to another dictionary stores its images, reads notesInfo and writes "
        "only the definition fields; undoing writes the old values back. Undoing an overwrite, or "
        "editing chosen fields, reads notesInfo around the write and sends only the fields that "
        "change. A made card's note type, tags and decks are read with notesInfo, then getDecks on "
        "its cards (findCards nid: first if notesInfo names none). Media dedup reads "
        "getMediaDirPath, findNotes deck:* and notesInfo in batches, then rewrites fields, templates "
        "and styling and deletes files in multi batches of 100."
    ),
}

ENVELOPE = {"version": 6, "params": "omit-when-empty", "key": "absent", "method": "POST"}

# _addNoteDuplicateOptions: deck and 'deck root' scopes send duplicateScope deck with the (root) deck's name.
DECK_SCOPE = {
    "duplicateScope": "deck",
    "duplicateScopeOptions": {"deckName": str, "checkChildren": True, "checkAllModels": True},
}
COLLECTION_SCOPE = {
    "duplicateScope": "collection",
    "duplicateScopeOptions": {"checkChildren": False, "checkAllModels": True},
}

BATCHED = {"version": 6}  # requestMulti: each sub-action with version 6

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            # The duplicate allowed by the setting or by 'add as duplicate', in either scope.
            {"note": {**NOTE, "options": {"allowDuplicate": False, **DECK_SCOPE}}},
            {"note": {**NOTE, "options": {"allowDuplicate": True, **DECK_SCOPE}}},
            {"note": {**NOTE, "options": {"allowDuplicate": False, **COLLECTION_SCOPE}}},
            {"note": {**NOTE, "options": {"allowDuplicate": True, **COLLECTION_SCOPE}}},
        ],
        ("result", "error"),
    ),
    "addTags": ([{"notes": [int], "tags": str}], ("result~present", "error")),
    # duplicatesForAdd: up to 100 notes, the first field only, no tags, allowDuplicate always false.
    "canAddNotesWithErrorDetail": (
        [
            {
                "notes": [
                    {
                        "deckName": str,
                        "fields": {str: str},
                        "modelName": str,
                        "options": {"allowDuplicate": False, **DECK_SCOPE},
                    }
                ]
            },
            {
                "notes": [
                    {
                        "deckName": str,
                        "fields": {str: str},
                        "modelName": str,
                        "options": {"allowDuplicate": False, **COLLECTION_SCOPE},
                    }
                ]
            },
        ],
        ("result[*].canAdd", "result[*].error", "error"),
    ),
    # Reordering new cards (listNewCards), in batches of 200.
    "cardsInfo": (
        [{"cards": [int]}],
        (
            "result[*].cardId",
            "result[*].note",
            "result[*].ord",
            "result[*].due",
            "result[*].type",
            "result[*].queue",
            "result[*].modelName",
            "result[*].deckName",
            "result[*].fields.*.value",
            "error",
        ),
    ),
    "createDeck": ([{"deck": str}], ("result~present", "error")),
    # The Lapis note type.
    "createModel": (
        [
            {
                "modelName": str,
                "inOrderFields": [str],
                "css": str,
                "isCloze": False,
                "cardTemplates": [{"Name": str, "Front": str, "Back": str}],
            }
        ],
        ("result~present", "error"),
    ),
    "deckNames": ([{}], ("result", "error")),
    "deckNamesAndIds": ([{}], ("result", "error")),
    "deleteMediaFile": ([{"filename": str}], ("result~present", "error")),
    "deleteNotes": ([{"notes": [int]}], ("result~present", "error")),
    "findCards": ([{"query": str}], ("result", "error")),
    "findNotes": ([{"query": str}], ("result", "error")),
    # _guardSelfLoop, only while its own compatible server is on: not an AnkiConnect action.
    "fushiIdentify": ([{}], ("result",)),
    # activeProfile: the note handle's collection identity (host:port/profile), asked before reading or
    # writing a note and before addNote; 'unsupported action' reads as an empty profile.
    "getActiveProfile": ([{}], ("result", "error")),
    # noteMeta: a made card's deck names (the answer's keys), only when it has cards.
    "getDecks": ([{"cards": [int]}], ("result~keys", "error")),
    "getMediaDirPath": ([{}], ("result", "error")),
    # mediaFileExists: the exact filename as the pattern, for a card with one file.
    "getMediaFilesNames": ([{"pattern": str}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "modelNamesAndIds": ([{}], ("result", "error")),
    "modelStyling": ([{"modelName": str}], ("result.css", "error")),
    "modelTemplates": ([{"modelName": str}], ("result.*.Front", "result.*.Back", "error")),
    "multi": (
        [
            # readModelDefinition: one round trip before each card is added.
            {
                "actions": [
                    {"action": "modelNames", **BATCHED},
                    {"action": "modelFieldNames", **BATCHED},
                    {"action": "modelTemplates", **BATCHED},
                    {"action": "modelStyling", **BATCHED},
                ]
            },
            # Media dedup.
            {"actions": [{"action": "updateNoteFields", **BATCHED}]},
            # Media dedup, and removing a failed card's uploads.
            {"actions": [{"action": "deleteMediaFile", **BATCHED}]},
            # A card's media when it has two files or more: asked about, then stored.
            {"actions": [{"action": "getMediaFilesNames", **BATCHED}]},
            {"actions": [{"action": "storeMediaFile", **BATCHED}]},
            # Refreshing the settings, with two note types or more.
            {"actions": [{"action": "modelFieldNames", **BATCHED}]},
            # Several duplicate checks at once, without canAddNotesWithErrorDetail.
            {"actions": [{"action": "findNotes", **BATCHED}]},
        ],
        ("result[*].result", "result[*].error", "error"),
    ),
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].tags",
            "result[*].cards",
            "result[*].fields.*.value",
            "error",
        ),
    ),
    "storeMediaFile": (
        [
            # The path when Anki is on this computer (loopback host), else the data.
            {"filename": str, "path": str},
            {"filename": str, "data": str},
        ],
        ("result~present", "error"),
    ),
    "updateModelStyling": ([{"model": {"name": str, "css": str}}], ("result~present", "error")),
    "updateModelTemplates": (
        [{"model": {"name": str, "templates": {str: {"Front": str, "Back": str}}}}],
        ("result~present", "error"),
    ),
    "updateNoteFields": (
        [
            # Overwriting a card: every field, those not mapped empty; or only the fields chosen.
            # Swapping the main definition, or undoing it: only the definition fields.
            # Undoing an overwrite, or editing chosen fields: only those that change.
            {"note": {"id": int, "fields": {str: (str, "")}}},
            {"note": {"id": int, "fields": {str: str}}},
            # All of them emptied, or put back to empty.
            {"note": {"id": int, "fields": {str: ""}}},
        ],
        ("result~present", "error"),
    ),
    "version": ([{}], ("result~present", "error")),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
