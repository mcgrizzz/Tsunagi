"""Game Sentence Miner: watches for notes Yomitan adds and fills in audio, screenshot and sentence."""

from clients.support import NOTE

CLIENT = {
    "name": "Game Sentence Miner",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Adds audio, screenshots and sentences to mined notes",
    "kind": "mining",  # its heading on the site: mining, sync or other
    # Actions it sends that aren't checked: before each update it asks for the Browser's selected
    # notes (anki_gui_deselect_if_open) and opens the Browser empty (nid:1) when the note was
    # selected, or on it when open_anki_in_browser is set; a notification or session review opens
    # the note's editor; setup can import a deck file.
    "untested": ["guiBrowse", "guiEditNote", "guiImportFile", "guiSelectedNotes"],
    "repo": "https://github.com/bpwhelan/GameSentenceMiner",
    "commit": "b16b912",
    "read": "2026-12-22",
    "files": [
        "src-tauri/src/anki_cards.rs",
        "src-tauri/src/anki_connect.rs",
        "src-tauri/src/anki_edit.rs",
        "src-tauri/src/anki_group.rs",
        "src-tauri/src/anki_media.rs",
        "src-tauri/src/anki_monitor.rs",
        "src-tauri/src/anki_poll.rs",
        "src-tauri/src/anki_sync.rs",
        "src-tauri/src/app_lifecycle.rs",
        "src-tauri/src/card_dialog/reviews.rs",
        "src-tauri/src/mining/encounters.rs",
        "src-tauri/src/mining/encounters/index.rs",
        "src-tauri/src/mining/mod.rs",
        "src-tauri/src/mining/pipeline.rs",
        "src-tauri/src/mining_settings.rs",
        "src-tauri/src/obs/mobile_mine.rs",
        "src-tauri/src/recommended_anki.rs",
        "native/gsm-history/src/anki_sync.rs",
        "native/gsm-mining/src/gateway/report_http.rs",
    ],
    # Other tools' code, left out of the scan and the daily check: the bundled Hachidori and Yomitan.
    # scripts/ is a developer's test script against a fake Anki, not part of the app.
    "skip": ["GSM_Overlay/", "scripts/"],
    "uses": "reqwest (Rust, Tauri), version 6, params always sent ({} when none), key only when configured",
    "notes": "Rewritten in Rust since the last read (the Python anki.py and its modules are gone). "
    "src-tauri/src/anki_connect.rs builds every body ({version, action, params}, a trimmed "
    "api_key as key when one is set, into each sub-action of a multi too, which it never "
    "sends) and reads {result, error} with no other key allowed; storeMediaFile "
    "(anki_media.rs) streams its body from the file and reads the stored name from result. "
    "The error 'A collection operation is active.' is retried (the rewritten AnkiConnect's); "
    "Tsunagi never sends it: a request waits for Anki, as before. Field names follow the "
    "user's settings (defaults Expression, Sentence, SentenceAudio, Picture); the cases map "
    "the word to Front and the sentence to Back of the seeded Basic note. Media names have "
    "no folder (<game>_<time>_<hash>.<ext>, gsm_encounter_<hash>_<kind>.<ext>). A mined "
    "note is written with updateNoteFields, then addTags and removeTags (tag overlay) only "
    "when there are tags to add or the overlay tag is to go; a note with no field to write "
    "can still send updateNoteFields with {} fields. Mobile mining (obs/mobile_mine.rs) adds "
    "a dictionary note from the desktop reader (findNotes tag:..., modelFieldNames, addNote "
    "with allowDuplicate true); that note's own keys come from the bundled dictionary host "
    "and aren't read here. The bundled Hachidori and Yomitan extensions in GSM_Overlay are "
    "separate clients, not covered here.",
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    # Mobile mining's dictionary note (obs/mobile_mine.rs), after a findNotes tag search found none.
    "addNote": ([{"note": {**NOTE, "options": {"allowDuplicate": True}}}], ("result", "error")),
    "addTags": ([{"notes": [int], "tags": str}], ("",)),
    "cardsInfo": (
        [{"cards": [int]}],
        (
            "result[*].cardId",
            "result[*].note",
            "result[*].deckName",
            "result[*].queue",
            "result[*].type",
            "result[*].due",
            "result[*].interval",
            "result[*].factor",
            "result[*].reps",
            "result[*].lapses",
            "error",
        ),
    ),
    "createDeck": ([{"deck": str}], ("",)),
    "deckNames": ([{}], ("",)),
    # card_dialog/reviews.rs cleanup: deletes a media file only when no template, style or note names it.
    "deleteMediaFile": ([{"filename": str}], ("",)),
    "deleteNotes": ([{"notes": [int]}], ("",)),
    "findCards": ([{"query": str}], ("",)),
    "findNotes": ([{"query": str}], ("result", "")),
    # Binds a review or a grouped note to the open profile (a string).
    "getActiveProfile": ([{}], ("",)),
    "getReviewsOfCards": ([{"cards": [int]}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("",)),
    "modelNames": ([{}], ("",)),
    "modelStyling": ([{"modelName": str}], ("",)),
    "modelTemplates": ([{"modelName": str}], ("",)),
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].tags",
            "result[*].fields",
            "result[*].cards",
            "result[*].mod",
            "error",
        ),
    ),
    "removeTags": ([{"notes": [int], "tags": str}], ("",)),
    "storeMediaFile": ([{"data": str, "filename": str}], ("result", "error")),
    # Mined note, review save, repeat encounter and field grouping: a field written empty (no audio
    # or picture to put in it), or none at all when only tags change.
    "updateNoteFields": (
        [
            {"note": {"fields": {str: str}, "id": int}},
            {"note": {"fields": {str: (str, "")}, "id": int}},
            {"note": {"fields": {}, "id": int}},
        ],
        ("",),
    ),
    "version": ([{}], ("",)),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
