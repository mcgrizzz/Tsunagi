"""Saladict: pop-up dictionary browser extension; syncs its notebook into Anki.

All calls go through `request` in the AnkiConnect sync service: an axios POST
of {key, version: 6, action, params}, with `key: null` when none is set and
`params: {}` when there are none. An answer without a `result` key is taken
as a too-old AnkiConnect, a truthy `error` is thrown, else `result` is used.
"""

CLIENT = {
    "name": "Saladict",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Pop-up dictionary extension; syncs its notebook",
    "kind": "mining",   # its heading on the site: mining, sync or other
    "untested": ["sync"],   # actions it sends that aren't checked
    "repo": "https://github.com/crimx/ext-saladict",
    "commit": "5688d75",
    "read": "2026-12-06",
    "files": [
        "src/background/sync-manager/services/ankiconnect/index.ts",
        "src/options/components/Entries/Notebook/sync-services/ankiconnect.tsx",
        "src/content/components/WordEditor/Notes.tsx",
    ],
    "uses": "axios, default branch dev",
    "notes": "Defaults: deck 'Saladict', note type 'Saladict Word' (a Cloze type), no tags. After adding, it sends "
             "sync if 'syncServer' is on, and ignores its errors. A note type that isn't Cloze (made by an "
             "older Saladict) stops syncing until migrated; the migration uses AnkiConnect's JSON-RPC API "
             "(/api/v1), which Tsunagi answers 404, so Saladict says migration is unsupported.",
}

ENVELOPE = {"version": 6, "params": "always", "key": "null", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            {
                "note": {
                    "deckName": str,
                    "fields": {str: ("", str)},
                    "modelName": str,
                    "options": {"allowDuplicate": False, "duplicateScope": "deck"},
                    "tags": [],
                },
            },
        ],
        ("result", "error"),
    ),
    "createDeck": ([{"deck": str}], ("result", "error")),
    "createModel": (
        [
            {
                "cardTemplates": [{"Back": str, "Front": str, "Name": str}],
                "css": str,
                "inOrderFields": [str],
                "isCloze": True,
                "modelName": str,
            },
        ],
        ("error",),
    ),
    "deckNames": ([{}], ("result", "error")),
    # Before every upload: a type other than 1 (Cloze) is refused.
    "findModelsByName": ([{"modelNames": [str]}], ("result[*].type", "error")),
    "findNotes": ([{"query": str}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "updateModelTemplates": (
        [{"model": {"name": str, "templates": {str: {"Back": str, "Front": str}}}}],
        ("result", "error"),
    ),
    "updateNoteFields": ([{"note": {"fields": {str: ("", str)}, "id": int}}], ("result", "error")),
    "version": ([{}], ("result", "error")),
}
