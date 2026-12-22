"""Hoshi Reader Android: EPUB reader for Android (Japanese, English, Chinese, Korean); mines lookups into Anki.

AnkiDroid's API is the default backend (AnkiDroidClient.kt, not covered here); AnkiConnect
is the other choice, to a URL typed by the user (no default). Every request goes through
app/src/main/java/moe/antimony/hoshi/features/anki/AnkiConnectBackend.kt `request`:
HttpURLConnection POST, Content-Type application/json, {action, version: 6}, params only
when given, key only when an API key is set, 10 s timeouts. A non-null `error` throws;
otherwise `result` is returned (null as none).
"""

from clients.support import NOTE

CLIENT = {
    "name": "Hoshi Reader Android",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "EPUB reader for Android; mines words",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": ["guiBrowse", "sync"],  # actions it sends that aren't checked
    "repo": "https://github.com/HuangAntimony/Hoshi-Reader-Android",
    "commit": "4094c28",
    "read": "2026-12-22",
    "files": [
        "app/src/main/java/moe/antimony/hoshi/features/anki/AnkiConnectBackend.kt",
        "app/src/main/java/moe/antimony/hoshi/features/anki/AnkiConnectUrlValidator.kt",
        "app/src/main/java/moe/antimony/hoshi/features/anki/AnkiRepository.kt",
        "app/src/main/java/moe/antimony/hoshi/features/anki/AnkiModels.kt",
        "app/src/main/java/moe/antimony/hoshi/network/PrivateHttpHost.kt",
    ],
    "uses": "HttpURLConnection, version 6, params left out when none, key only when set; "
    "one POST per action, no multi",
    "notes": (
        "Runs on the phone or tablet: the requests come from another device on the LAN (http is "
        "allowed only to localhost, .local and private addresses) or from anywhere to a remote "
        "HTTPS host. Cards mined are queued on the device and sent when AnkiConnect answers "
        "version (checked again with backoff while it doesn't): each card's media, then addNote, "
        "whose result must be a note ID; a note refused as a duplicate leaves the queue. A "
        "duplicate check starts with version, or uses the queue's last answer. Duplicates are checked "
        "with canAddNotesWithErrorDetail, one note per card format (first field only, "
        "allowDuplicate false), reading result[0].canAdd. Media are stored first with "
        "storeMediaFile, whose result must be the filename sent, and referenced in the fields; "
        "the cover only when getMediaFilesNames "
        "(the filename as the pattern) doesn't list it. Empty fields are left out of addNote. "
        "'Force Sync' sends sync after each add."
    ),
}

ENVELOPE = {"version": 6, "params": "omit-when-empty", "key": "absent", "method": "POST"}

# ankiConnectDuplicateOptions: allowDuplicate always; deck-root is scope deck with the
# root deck and checkChildren; 'Check all note types' adds checkAllModels.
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

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            # Each scope setting, duplicates allowed or not; tags left out when there are none.
            *(
                {"note": {**NOTE, "options": {**s, "allowDuplicate": allow}}}
                for s in SCOPES
                for allow in (False, True)
            ),
            {
                "note": {
                    "deckName": str,
                    "fields": {str: str},
                    "modelName": str,
                    "options": {**COLLECTION, "allowDuplicate": False},
                }
            },
        ],
        ("result", "error"),
    ),
    "canAddNotesWithErrorDetail": (
        [
            {
                "notes": [
                    {
                        "deckName": str,
                        "fields": {str: str},
                        "modelName": str,
                        "options": {**s, "allowDuplicate": False},
                    }
                ]
            }
            for s in SCOPES
        ],
        ("result[0].canAdd", "error"),
    ),
    "deckNames": ([{}], ("result", "error")),
    "getMediaFilesNames": ([{"pattern": str}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "storeMediaFile": ([{"data": str, "filename": str}], ("result", "error")),
    "version": ([{}], ("error",)),
}
