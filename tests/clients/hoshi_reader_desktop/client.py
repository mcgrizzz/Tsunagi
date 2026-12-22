"""Hoshi Reader Desktop: the Hoshi Reader EPUB reader for macOS and Windows (Tauri); mines lookups into Anki.

The Rust side talks to AnkiConnect, not the web view: src-tauri/src/anki.rs
`anki_request_timeout` POSTs with reqwest's .json() (Content-Type application/json) to
the configured URL, http://127.0.0.1:8765 by default: {action, version: 6}, params only
when not null, key only when an API key is set, a 10 s timeout (2 s for the version
ping). A non-empty string `error` is an error; otherwise `result` (the whole answer when
there's no result key) is returned.
"""

from clients.support import NOTE

CLIENT = {
    "name": "Hoshi Reader Desktop",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "EPUB reader for macOS and Windows; mines words",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": ["guiBrowse", "sync"],  # actions it sends that aren't checked
    "repo": "https://github.com/Manhhao/Hoshi-Reader-Desktop",
    "commit": "5524ec5",
    "read": "2026-12-17",
    "files": [
        "src-tauri/src/anki.rs",
    ],
    "uses": "reqwest from the Rust backend, version 6, params left out when none, key only when set; "
    "one POST per action, no multi",
    "notes": (
        "Sends from the same machine, to 127.0.0.1 by default. Duplicates are checked with "
        "canAddNotesWithErrorDetail (first field only, no allowDuplicate), reading result[*].canAdd. "
        "A field mapped to {audio}, {sasayaki-audio} or {book-cover} is sent empty and the media "
        "appended to it. When the URL's host is localhost, 127.0.0.1 or ::1 the cover is sent by "
        "path (a Windows path has backslashes, not covered: references are recorded on Linux); "
        "otherwise getMediaFilesNames (the filename as the pattern) tells whether it is stored, "
        "and it is sent as data if not. 'Overwrite' duplicates: findNotes, then updateNote of the "
        "newest id with the whole note, empty fields dropped except those the media fill, and "
        "tags always sent, so a format without tags clears the note's tags. Each scope setting is "
        "listed with a plain note, and the media and missing tags with the default settings, "
        "not every combination."
    ),
}

ENVELOPE = {"version": 6, "params": "omit-when-empty", "key": "absent", "method": "POST"}

BY_DATA = {"data": str, "fields": [str], "filename": str}

BY_PATH = {"fields": [str], "filename": str, "path": str}

# duplicate_options: deck-root is scope deck with the root deck and checkChildren;
# 'Check all note types' adds checkAllModels.
COLLECTION = {"duplicateScope": "collection"}
DECK = {"duplicateScope": "deck"}
DECK_ROOT = {
    "duplicateScope": "deck",
    "duplicateScopeOptions": {"checkChildren": True, "deckName": str},
}
SCOPES = [
    COLLECTION,
    DECK,
    DECK_ROOT,
    {**COLLECTION, "duplicateScopeOptions": {"checkAllModels": True}},
    {**DECK, "duplicateScopeOptions": {"checkAllModels": True}},
    {
        "duplicateScope": "deck",
        "duplicateScopeOptions": {"checkAllModels": True, "checkChildren": True, "deckName": str},
    },
]

# The default settings: collection scope, duplicates prevented.
DEFAULT = {**COLLECTION, "allowDuplicate": False}

# 'Overwrite': allowDuplicate true.
OVERWRITE = {**COLLECTION, "allowDuplicate": True}

EMPTIED = {str: (str, "")}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            # Each scope setting, duplicates prevented or added ('Add' and 'Overwrite' with no match).
            *(
                {"note": {**NOTE, "options": {**s, "allowDuplicate": allow}}}
                for s in SCOPES
                for allow in (False, True)
            ),
            # A handlebar that resolves to nothing, or a media field whose media failed; no tags.
            {"note": {**NOTE, "fields": EMPTIED, "options": DEFAULT}},
            {"note": {"deckName": str, "fields": {str: str}, "modelName": str, "options": DEFAULT}},
            # Word and sentence audio; the cover by path (a local Anki) or as data.
            {"note": {**NOTE, "fields": EMPTIED, "audio": [BY_DATA], "options": DEFAULT}},
            {"note": {**NOTE, "fields": EMPTIED, "picture": [BY_PATH], "options": DEFAULT}},
            {
                "note": {
                    **NOTE,
                    "fields": EMPTIED,
                    "audio": [BY_DATA],
                    "picture": [BY_PATH],
                    "options": DEFAULT,
                }
            },
            {
                "note": {
                    **NOTE,
                    "fields": EMPTIED,
                    "audio": [BY_DATA],
                    "picture": [BY_DATA],
                    "options": DEFAULT,
                }
            },
        ],
        ("error",),
    ),
    "canAddNotesWithErrorDetail": (
        [
            {"notes": [{"deckName": str, "fields": {str: str}, "modelName": str, "options": s}]}
            for s in SCOPES
        ],
        ("result[*].canAdd", "error"),
    ),
    "deckNames": ([{}], ("result", "error")),
    "findNotes": ([{"query": str}], ("result", "error")),
    "getMediaFilesNames": ([{"pattern": str}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "storeMediaFile": ([{"data": str, "filename": str}], ("error",)),
    "updateNote": (
        [
            {"note": {**NOTE, "id": int, "options": OVERWRITE}},
            {"note": {**NOTE, "id": int, "tags": [], "options": OVERWRITE}},
            {
                "note": {
                    **NOTE,
                    "id": int,
                    "fields": EMPTIED,
                    "audio": [BY_DATA],
                    "options": OVERWRITE,
                }
            },
        ],
        ("error",),
    ),
    "version": ([{}], ("error",)),
}
