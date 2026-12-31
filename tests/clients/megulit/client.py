"""MeguLit: visual-novel reader (Electron, Windows) with lookups; mines words into Anki and reviews them through Anki's reviewer.

Two request helpers, both fetch POST {action, version: 6, params} with params
always present ({} when empty), Content-Type application/json, no key:
core/anki.cjs `Anki.call` (mining, statistics, note type upkeep, the grammar
decks; 15 s timeout) and services/anki-review.cjs `AnkiReviewer.call` (the
Learning page's review; 10 s timeout). A truthy error throws (the reviewer
sorts it by text: 'review is not currently active', unsupported action, key);
an answer without a `result` key fails; otherwise `result` is returned. The
reviewer also fails when the answer's Content-Type doesn't mention json
(another program on the port).
"""

from clients.support import NOTE

CLIENT = {
    "name": "MeguLit",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "Visual-novel reader with lookups; mines words and reviews them in Anki",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": [
        "guiAnswerCard",
        "guiCurrentCard",
        "guiDeckBrowser",
        "guiDeckOverview",
        "guiDeckReview",
        "guiPlayAudio",
        "guiShowAnswer",
    ],  # actions it sends that aren't checked
    "repo": "https://github.com/ilynthn/MeguLit",
    "commit": "9f06055",
    "read": "2026-12-31",
    "files": [
        "core/anki.cjs",
        "core/study-anki.cjs",
        "core/anki-process.cjs",
        "core/v4-config.cjs",
        "services/anki-actions.cjs",
        "services/anki-media.cjs",
        "services/anki-model.cjs",
        "services/anki-review.cjs",
        "services/anki-sync.cjs",
        "services/bluebook.cjs",
        "services/reader.cjs",
    ],
    "uses": "fetch, version 6, params always ({} when empty), no key, Content-Type application/json",
    "notes": (
        "Defaults: http://127.0.0.1:8765, deck and note type MeguLit, which it creates (createModel) and "
        "keeps current (modelFieldAdd, updateModelTemplates, updateModelStyling), replacing only a front, "
        "back or styling that is still its own text (read with modelTemplates and modelStyling), so your "
        "edits stay. Its autoplay switch updates the back the same way, and the settings page says when "
        "you have edited it. Once, after backing up modelTemplates and modelStyling, it removes the "
        "Reading field (modelFieldRemove) unless a template uses it. Mining finds its note by tag "
        "(megulit::<hash>) and updates it (updateNoteFields) or adds one, allowDuplicate true when the "
        "same word with another reading is elsewhere; media first with storeMediaFile. A note found under "
        "an old reading's tag also gets the new tag (addTags, its failure ignored). Statistics send "
        "getReviewsOfCards with the card ids as strings, which AnkiConnect answers with empty lists. "
        "The Learning page reviews in Anki's own reviewer: guiDeckReview, then guiCurrentCard (it reads "
        "cardId, question, answer, css, buttons, nextReviews, deckName, modelName, template and fields), "
        "guiShowAnswer, guiAnswerCard, guiPlayAudio and guiDeckBrowser to stop, and guiDeckOverview to "
        "show Anki on a deck (core/anki-process.cjs); those aren't covered. "
        "Practice reads cards with cardsInfo and their audio with modelTemplates and retrieveMediaFile; "
        "deck limits through getDeckConfig and saveDeckConfig (the whole preset sent back). Grammar "
        "decks (蓝宝书) are read with findNotes and notesInfo, and a downloaded .apkg imported with "
        "importPackage (on failure, opened with Anki). "
        "The `sync` in services/reader.cjs is MeguLit's own Anki.sync (mining), not the action. "
        "Words of a study language other than Japanese (core/study-anki.cjs, reached from Anki.sync) "
        'go to their own deck and note type per language, "MeguLit · <language>" and "MeguLit (<code>)", '
        "with modelNames and deckNames checked first, then createModel (once, fields and one template in "
        "the call), modelFieldNames, modelTemplates, createDeck, and findNotes by tag; an existing note "
        "is accepted only when its tags hold megulit::<key> (notesInfo) and all its cards' deckName "
        "is that deck (cardsInfo), then updateNoteFields, else addNote with allowDuplicate true."
    ),
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

READS = ("result", "error")
# Only that it succeeded: a truthy error throws, and the answer must have a result key.
DONE = ("result~present", "error")

# saveDeckConfig sends getDeckConfig's answer back with new.perDay and rev.perDay changed:
# here as AnkiConnect answers it for the Default preset of a new collection.
DECK_CONFIG = {
    "answerAction": int,
    "autoplay": True,
    "buryInterdayLearning": False,
    "desiredRetention": float,
    "dyn": False,
    "easyDaysPercentages": [float],
    "fsrsParams5": [],
    "fsrsParams6": [],
    "fsrsWeights": [],
    "id": int,
    "ignoreRevlogsBeforeDate": "",
    "interdayLearningMix": int,
    "lapse": {
        "delays": [float],
        "leechAction": int,
        "leechFails": int,
        "minInt": int,
        "mult": float,
    },
    "maxTaken": int,
    "mod": int,
    "name": str,
    "new": {
        "bury": False,
        "delays": [float],
        "initialFactor": int,
        "ints": [int],
        "order": int,
        "perDay": int,
    },
    "newGatherPriority": int,
    "newMix": int,
    "newPerDayMinimum": int,
    "newSortOrder": int,
    "questionAction": int,
    "replayq": True,
    "rev": {
        "bury": False,
        "ease4": float,
        "hardFactor": float,
        "ivlFct": float,
        "maxIvl": int,
        "perDay": int,
    },
    "reviewOrder": int,
    "secondsToShowAnswer": float,
    "secondsToShowQuestion": float,
    "sm2Retention": float,
    "stopTimerOnAnswer": False,
    "timer": int,
    "usn": int,
    "waitForAudio": True,
    "weightSearch": "",
}

# A mined note: Audio, SentenceAudio, Screenshot and others are "" when there's none.
MINED = {**NOTE, "fields": {str: (str, "")}, "tags": [str]}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    "addNote": (
        [
            {"note": {**MINED, "options": {"allowDuplicate": False}}},
            {"note": {**MINED, "options": {"allowDuplicate": True}}},
        ],
        READS,
    ),
    "addTags": ([{"notes": [int], "tags": str}], DONE),
    # Practice skips a card whose Game field names a hidden game, or whose note is linked only to hidden
    # words (services/anki-review.cjs sourceHidden).
    "cardsInfo": (
        [{"cards": [int]}],
        (
            "result[*].cardId",
            "result[*].type",
            "result[*].queue",
            "result[*].interval",
            "result[*].question",
            "result[*].answer",
            "result[*].css",
            "result[*].modelName",
            "result[*].ord",
            "result[*].fields.*.value",
            "result[*].fields.*.order",
            "result[*].note",
            "result[*].deckName",
            "error",
        ),
    ),
    "createDeck": ([{"deck": str}], DONE),
    "createModel": (
        [
            {
                "cardTemplates": [{"Back": str, "Front": str, "Name": str}],
                "css": str,
                "inOrderFields": [str],
                "modelName": str,
            }
        ],
        DONE,
    ),
    "deckNames": ([{}], READS),
    # Newest decks first; on an error it asks deckNames instead.
    "deckNamesAndIds": ([{}], READS),
    "findCards": ([{"query": str}], READS),
    "findNotes": ([{"query": str}], READS),
    "getDeckConfig": ([{"deck": str}], READS),
    # The deck picker's due and new counts (deckCounts), the finished screen's total.
    "getDeckStats": (
        [{"decks": [str]}],
        (
            "result.*.total_in_deck",
            "result.*.deck_id",
            "result.*.name",
            "result.*.new_count",
            "result.*.learn_count",
            "result.*.review_count",
            "error",
        ),
    ),
    "getNumCardsReviewedToday": ([{}], READS),
    # core/anki.cjs statsBatch: cardIds.map(String).
    "getReviewsOfCards": ([{"cards": [str]}], ("result.*[*].id", "error")),
    "importPackage": ([{"path": str}], DONE),
    "modelFieldAdd": ([{"fieldName": str, "index": int, "modelName": str}], DONE),
    "modelFieldNames": ([{"modelName": str}], READS),
    "modelFieldRemove": ([{"fieldName": str, "modelName": str}], DONE),
    "modelNames": ([{}], READS),
    # Kept whole in a backup file before Reading is removed.
    "modelStyling": ([{"modelName": str}], READS),
    "modelTemplates": ([{"modelName": str}], READS),
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].cards",
            "result[*].tags",
            "result[*].fields.*.value",
            "error",
        ),
    ),
    "retrieveMediaFile": ([{"filename": str}], READS),
    "saveDeckConfig": ([{"config": DECK_CONFIG}], READS),
    "storeMediaFile": ([{"data": str, "filename": str}], DONE),
    "updateModelStyling": ([{"model": {"css": str, "name": str}}], DONE),
    "updateModelTemplates": (
        [{"model": {"name": str, "templates": {str: {"Back": str, "Front": str}}}}],
        DONE,
    ),
    "updateNoteFields": (
        [
            # The reading rule applied to old notes: hiragana, or "" for a word without kanji.
            {"note": {"fields": {str: str}, "id": int}},
            {"note": {"fields": {str: ""}, "id": int}},
            # Mining a word it already has: the fields it fills, some empty.
            {"note": {"fields": {str: (str, "")}, "id": int}},
        ],
        DONE,
    ),
    "version": ([{}], READS),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
