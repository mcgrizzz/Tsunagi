"""Jiten (jiten.moe): imports known words, review history and card media from Anki."""

CLIENT = {
    "name": "Jiten",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Imports known words and review history (jiten.moe)",
    "kind": "other",  # its heading on the site: mining, sync or other
    "repo": "https://github.com/Sirush/Jiten",
    "commit": "2afeea8",
    "read": "2026-12-19",
    "files": [
        "Jiten.Web/app/components/AnkiConnectImport.vue",
        "Jiten.Web/app/composables/useAnkiMediaImport.ts",
        "Jiten.Web/app/utils/ankiMediaExtract.ts",
    ],
    "uses": (
        "its own ankiInvoke (version 6, params always sent, {} when empty) and yanki-connect 3.2.4 "
        "(3efb97b, src/client.ts: version 6, params left out when undefined) for deckNamesAndIds, "
        "findCards and the cardsInfo fallback"
    ),
    "notes": (
        "A website (https://jiten.moe) calling http://127.0.0.1:8765 from the browser. cardsInfo with "
        "a fields filter is probed with cards: [] and, if it fails, plain cardsInfo is used. "
        "getReviewsOfCards is probed with cards: []. Before importing, findCards with cid:0 checks for "
        "AnkiConnect Android (it must answer a list). findCards runs once per deck the user opens "
        "(each step-2 load), cardsInfo once per 500 or 2000 cards, multi retrieveMediaFile in batches. "
        "A card's kind comes from both queue and type (utils/ankiCardImport.ts classifyAnkiCard), so "
        "buried cards keep their underlying state."
    ),
}

# AnkiConnectImport.vue: fetch with a string body and no Content-Type, so text/plain;charset=UTF-8.
ENVELOPE = {
    "version": 6,
    "params": "omit-when-empty",
    "key": "absent",
    "method": "POST",
    "content_type": "text",
}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "cardsInfo": (
        [{"cards": [], "fields": [str]}, {"cards": [int], "fields": [str]}, {"cards": [int]}],
        (
            "result",
            "error",
            "result[*].cardId",
            "result[*].queue",
            "result[*].type",
            "result[*].fields",
            "result[*].interval",
            "result[*].factor",
            "result[*].due",
            "result[*].reps",
            "result[*].lapses",
            "result[*].mod",
        ),
    ),
    "deckNamesAndIds": ([{}], ("result", "error")),
    "findCards": ([{"query": str}], ("result", "error")),
    "getReviewsOfCards": ([{"cards": []}, {"cards": [int]}], ("result", "error")),
    "multi": (
        [{"actions": [{"action": "retrieveMediaFile", "version": int}]}],
        ("result", "error"),
    ),
    "retrieveMediaFile": ([{"filename": str}], ("result", "error")),
    "version": ([{}], ("result", "error")),
}
