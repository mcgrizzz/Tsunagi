"""Game Sentence Miner: watches for notes Yomitan adds and fills in audio, screenshot and sentence."""

from clients.support import PATH

CLIENT = {
    "name": "Game Sentence Miner",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Adds audio, screenshots and sentences to mined notes",
    "kind": "mining",   # its heading on the site: mining, sync or other
    # Actions it sends that aren't checked: before each update it asks for the Browser's selected
    # notes (anki.py update_anki_card) and opens the note there when it was selected; a notification
    # or session review opens the note's editor; setup can import a deck file.
    "untested": ["guiBrowse", "guiEditNote", "guiImportFile", "guiSelectedNotes"],
    "needs": ("0.7.5", "for media files named with a folder"),
    "repo": "https://github.com/bpwhelan/GameSentenceMiner",
    "commit": "d7fecfc",
    "read": "2026-11-30",
    "files": [
        "GameSentenceMiner/anki.py",
        "GameSentenceMiner/anki_setup.py",
        "GameSentenceMiner/ui/config_gui_qt.py",
        "GameSentenceMiner/util/cron/anki_card_sync.py",
        "GameSentenceMiner/util/cron/anki_word_sync.py",
        "GameSentenceMiner/web/anki_api_endpoints.py",
        "GameSentenceMiner/util/platform/notification.py",
        "GameSentenceMiner/session_review.py",
    ],
    # Other tools' code, left out of the scan and the daily check: the bundled Hachidori and Yomitan.
    "skip": ["GSM_Overlay/"],
    "uses": "requests.post, version 6, params always sent ({} when none); urllib for anki_word_sync.py",
    "notes": "anki.py invoke needs exactly the two keys result and error. Field names follow the "
             "user's settings (defaults Expression, Sentence, SentenceAudio, Picture); the cases map "
             "the word to Front and the sentence to Back of the seeded Basic note. The bundled "
             "Hachidori and Yomitan extensions in GSM_Overlay are separate clients, not covered here. "
             "invoke retries the error 'A collection operation is active.' (the rewritten AnkiConnect's); "
             "Tsunagi never sends it: a request waits for Anki, as before.",
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addTags": ([{"notes": [int], "tags": str}], ("",)),
    "cardsInfo": (
        [{"cards": [int]}],
        ("result[*].cardId", "result[*].note", "result[*].deckName", "result[*].queue", "result[*].type", "result[*].due", "result[*].interval", "result[*].factor", "result[*].reps", "result[*].lapses", "error"),
    ),
    "createDeck": ([{"deck": str}], ("",)),
    "deckNames": ([{}], ("",)),
    # session_review.py: deletes a media file only when no template, style or note names it.
    "deleteMediaFile": ([{"filename": str}], ("",)),
    "deleteNotes": ([{"notes": [int]}], ("",)),
    "findCards": ([{"query": str}], ("",)),
    "findNotes": ([{"query": str}], ("result", "")),
    # session_review.py: binds a review to the open profile.
    "getActiveProfile": ([{}], ("",)),
    "getReviewsOfCards": ([{"cards": [int]}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("",)),
    "modelNames": ([{}], ("",)),
    "modelStyling": ([{"modelName": str}], ("",)),
    "modelTemplates": ([{"modelName": str}], ("",)),
    "notesInfo": (
        [{"notes": [int]}],
        ("result[*].noteId", "result[*].modelName", "result[*].tags", "result[*].fields", "result[*].cards", "error"),
    ),
    "removeTags": ([{"notes": [int], "tags": str}], ("",)),
    "storeMediaFile": ([{"data": str, "filename": PATH}], ("",)),
    "updateNoteFields": ([{"note": {"fields": {str: str}, "id": int}}], ("",)),
    "version": ([{}], ("",)),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
