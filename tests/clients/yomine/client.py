"""Yomine: a Japanese immersion miner; its AnkiConnect path (used when GET /v1/health isn't Tsunagi's)."""

from clients.support import NOTE

CLIENT = {
    "name": "Yomine",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Japanese immersion miner",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "note": "Uses Tsunagi's own API when it's installed, AnkiConnect otherwise. "
    "The checks here cover its AnkiConnect mode.",
    "by": "Tsunagi's author",  # shown next to its name: who made it, when that's worth saying
    # Its Tsunagi integration, used when GET /v1/health is Tsunagi's (backlog 6.168 adds its routes):
    # where its README sets it up, and its code.
    "tsunagi": {
        "docs": "https://github.com/mcgrizzz/Yomine#1-connect-anki",
        "files": ["src/anki/tsunagi.rs"],
    },
    "repo": "https://github.com/mcgrizzz/Yomine",
    "commit": "a64f0dd",
    "read": "2026-12-24",
    "files": [
        "src/anki/ankiconnect.rs",
        "src/anki/client.rs",
        "src/anki/sync.rs",
        "src-tauri/src/commands/mining.rs",
        "src-tauri/src/commands/anki.rs",
        "src-tauri/src/batches.rs",
        "src-tauri/src/media.rs",
    ],
    "uses": "reqwest; version 6, params left out when None, key only when set; one new connection per request",
    "notes": "Reads result and error only, never the HTTP status. An error containing 'duplicate' is a "
    "duplicate; one containing deck, model, note type, api key or permission is a setup error. "
    "notesInfo's {} for a deleted note is skipped.",
}

CLIP = [{"data": str, "fields": [str], "filename": str}]

ENVELOPE = {"version": 6, "params": "omit-when-empty", "key": "absent", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            {
                "note": {
                    **NOTE,
                    "audio": audio,
                    "options": {"allowDuplicate": False},
                    "picture": picture,
                }
            }
            # One without the other: its field isn't mapped, or it couldn't be cut.
            for audio in ([], CLIP)
            for picture in ([], CLIP)
        ],
        ("result", "error"),
    ),
    "deleteNotes": ([{"notes": [int]}], ("error",)),
    "findNotes": ([{"query": str}], ("result", "error")),
    "getActiveProfile": ([{}], ("result", "error")),
    "getIntervals": ([{"cards": [int]}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNamesAndIds": ([{}], ("result", "error")),
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].fields.*.value",
            "result[*].cards",
            "error",
        ),
    ),
    "retrieveMediaFile": ([{"filename": str}], ("result", "error")),
    "storeMediaFile": ([{"data": str, "filename": str}], ("result", "error")),
    "updateNoteFields": ([{"note": {"fields": {str: str}, "id": int}}], ("error",)),
    "version": ([{}], ("result", "error")),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
