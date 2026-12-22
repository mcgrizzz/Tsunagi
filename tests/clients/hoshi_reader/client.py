"""Hoshi Reader: Japanese EPUB reader for iOS with Yomitan dictionaries; mines lookups into Anki.

AnkiMobile's URL scheme is the default; AnkiConnect is opt-in (Settings, AnkiConnect,
'Use AnkiConnect'), to a server URL typed by the user (no default). Every request goes
through Core/Anki/AnkiManager.swift `ankiConnectRequest`: URLSession POST, Content-Type
application/json, {action, version: 6}, params only when given, key only when an API key
is set, a 10 s timeout. A string `error` throws; otherwise `result` is returned.
"""

from clients.support import NOTE

CLIENT = {
    "name": "Hoshi Reader",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "EPUB reader for iOS; mines words",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": ["guiBrowse", "sync"],  # actions it sends that aren't checked
    "repo": "https://github.com/Manhhao/Hoshi-Reader",
    "commit": "0bbdfc2",
    "read": "2026-11-30",
    "files": [
        "Core/Anki/AnkiManager.swift",
        "Models/Anki.swift",
        "Features/Settings/Anki/AnkiConnectView.swift",
    ],
    "uses": "URLSession, version 6, params left out when none, key only when set; one POST per action, no multi",
    "notes": (
        "Runs on the iPhone or iPad, and its footer says AnkiConnect runs on a separate device: the "
        "requests come from another device on the LAN (iOS asks for local network access), or "
        "from anywhere to a remote HTTPS host, never from the Anki machine itself. Duplicates are "
        "checked with canAddNotesWithErrorDetail (first field only, no allowDuplicate), reading "
        "result[*].canAdd. A field mapped to {audio}, {sasayaki-audio} or {book-cover} is left out "
        "of fields and named only by the media; the cover is sent once, getMediaFilesNames (the "
        "filename as the pattern) telling whether it is stored. Dictionary images go first with "
        "storeMediaFile, their errors ignored. 'Force Sync' sends sync after each add. Each scope "
        "setting is listed with a plain note, and the media and missing tags with the default "
        "settings, not every combination."
    ),
}

ENVELOPE = {"version": 6, "params": "omit-when-empty", "key": "absent", "method": "POST"}

BY_DATA = {"data": str, "fields": [str], "filename": str}

# duplicateOptions: deck-root is scope deck with the root deck and checkChildren;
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

# The default settings: collection scope, duplicates not allowed.
DEFAULT = {**COLLECTION, "allowDuplicate": False}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            # Each scope setting, duplicates allowed or not.
            *(
                {"note": {**NOTE, "options": {**s, "allowDuplicate": allow}}}
                for s in SCOPES
                for allow in (False, True)
            ),
            # A handlebar that resolves to nothing; no tags.
            {"note": {**NOTE, "fields": {str: (str, "")}, "options": DEFAULT}},
            {"note": {"deckName": str, "fields": {str: str}, "modelName": str, "options": DEFAULT}},
            # Word and sentence audio, and the cover (when getMediaFilesNames finds it missing).
            {"note": {**NOTE, "audio": [BY_DATA], "options": DEFAULT}},
            {"note": {**NOTE, "picture": [BY_DATA], "options": DEFAULT}},
            {"note": {**NOTE, "audio": [BY_DATA], "picture": [BY_DATA], "options": DEFAULT}},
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
    "getMediaFilesNames": ([{"pattern": str}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "storeMediaFile": ([{"data": str, "filename": str}], ("error",)),
    "version": ([{}], ("error",)),
}
