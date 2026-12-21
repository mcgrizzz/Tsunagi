"""Nagare: subtitle mining companion for Emby, Jellyfin, Plex and AudioBookShelf; a Rust server with a web UI.

Every request goes through src/anki.rs AnkiClient.invoke_retried: reqwest POST
{action, version: 6, params} as JSON (params always sent, {} when none, no
key) to anki.url (default http://localhost:8765, trailing slashes trimmed),
5 s to connect, 30 s in all. An answer whose error is present and not null
fails the request; otherwise result is used. A request that fails on the
network, or whose answer isn't JSON, is retried for updateNoteFields (2
times) and storeMediaFile (5), never for the others; an AnkiConnect error is
never retried. The browser UI and the userscript talk only to Nagare's own
server, never to AnkiConnect.

Two jobs:
- Card enhancement: polls findNotes "added:1" (or takes the note from an Anki
  add-on's beacon), reads the new notes with notesInfo, then, once confirmed,
  stores the sentence audio and a screenshot (storeMediaFile), writes the
  fields (updateNoteFields; the picture field set to "" when an audio-only
  retry removes a broken image) and adds and removes the configured tags. findCards "nid:N"
  gets the card ids to open a card in the browser.
- Word mining (src/word_mining/): checks the deck and note type
  (deckNames, modelNames, modelFieldNames), creates its own "Nagare Vocabulary"
  note type when missing (createModel, 7 fields), reads the words already in
  Anki (findNotes 'note:"M"', notesInfo in batches of 250), then adds each
  card (addNote, collection scope, no duplicates) tagged with a per-card
  marker it finds first (findNotes "tag:...") so a card saved before a lost
  answer isn't added twice.
"""

from clients.support import NOTE

CLIENT = {
    "name": "Nagare",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Subtitle timeline for Jellyfin, Emby, Plex and more; adds audio and screenshots to cards",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "repo": "https://github.com/bpwhelan/Nagare",
    "commit": "5b7aaa3",
    "read": "2026-12-16",
    # actions it sends that aren't checked: guiSelectedNotes and guiBrowse
    # (src/anki.rs deselect_for_merge, before a merge writes the original note).
    "untested": ["guiBrowse", "guiSelectedNotes"],
    "files": [
        "src/anki.rs",
        "src/api.rs",
        "src/word_mining/jobs.rs",
        "src/word_mining/mod.rs",
        "src/config.rs",
        "src/grouping/merge.rs",
    ],
    # A developer's test script, not part of the app.
    "skip": ["scripts/"],
    "uses": "reqwest, version 6, params always sent ({} when none), key only when configured",
    "notes": (
        "Field names follow the user's settings; the cases use the seeded Basic note. "
        "Since 1.5.0 (5b7aaa3) an anki.api_key setting adds a top-level key to every request "
        "(left out when empty); the cases send none. Kiku grouping (src/grouping/merge.rs) "
        "also sends getActiveProfile {}, deleteNotes {notes: [id]}, and guiSelectedNotes {} "
        'then guiBrowse {query: "nid:1"} when the original is open in the Browser. '
        "Word mining's own note type, created when missing, has the fields Word, Reading, "
        "Meaning, Sentence, SentenceAudio, Picture and Source."
    ),
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    # Word mining: a field left out when its mapping is empty; reading and meaning may be "".
    "addNote": (
        [
            {
                "note": {
                    **NOTE,
                    "fields": {str: (str, "")},
                    "options": {"allowDuplicate": False, "duplicateScope": "collection"},
                }
            }
        ],
        ("result", "error"),
    ),
    # Configured tags joined with spaces, after enhancement.
    "addTags": ([{"notes": [int], "tags": str}], ("error",)),
    # The "Nagare Vocabulary" note type, one template.
    "createModel": (
        [
            {
                "cardTemplates": [{"Back": str, "Front": str, "Name": str}],
                "css": str,
                "inOrderFields": [str],
                "modelName": str,
            }
        ],
        ("error",),
    ),
    # Kiku grouping: deletes the merged duplicate.
    "deleteNotes": ([{"notes": [int]}], ("error",)),
    "deckNames": ([{}], ("result", "error")),
    # "nid:N".
    "findCards": ([{"query": str}], ("result", "error")),
    # "added:1" (polling), 'note:"M"', "tag:nagare::word_miner::JOB::N".
    "findNotes": ([{"query": str}], ("result", "error")),
    # The result must be a non-empty string.
    "getActiveProfile": ([{}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].tags",
            "result[*].fields.*.value",
            "result[*].fields.*.order",
            "error",
        ),
    ),
    # Configured tags to remove after enhancement, joined with spaces.
    "removeTags": ([{"notes": [int], "tags": str}], ("error",)),
    # The stored name is read back (the requested one when result isn't text): no folder.
    "storeMediaFile": ([{"data": str, "filename": str}], ("result", "error")),
    # Enhancement: sentence, audio, picture ("" on an audio-only retry), translation and source fields.
    "updateNoteFields": ([{"note": {"fields": {str: (str, "")}, "id": int}}], ("error",)),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
