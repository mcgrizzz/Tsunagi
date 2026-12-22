"""Catalog entries first sent by MeguLit (https://github.com/ilynthn/MeguLit at fd0d420):
its requests that no other entry covers (tests/clients/megulit/client.py)."""

from pathlib import Path

from clients.catalog.standard import review_card
from clients.support import case, named

# getDeckConfig's answer for the Default preset of a new collection, as AnkiConnect gives it.
DEFAULT_PRESET = {
    "answerAction": 0,
    "autoplay": True,
    "buryInterdayLearning": False,
    "desiredRetention": 0.9,
    "dyn": False,
    "easyDaysPercentages": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
    "fsrsParams5": [],
    "fsrsParams6": [],
    "fsrsWeights": [],
    "id": 1,
    "ignoreRevlogsBeforeDate": "",
    "interdayLearningMix": 0,
    "lapse": {"delays": [10.0], "leechAction": 1, "leechFails": 8, "minInt": 1, "mult": 0.0},
    "maxTaken": 60,
    "mod": 0,
    "name": "Default",
    "new": {
        "bury": False,
        "delays": [1.0, 10.0],
        "initialFactor": 2500,
        "ints": [1, 4, 0],
        "order": 1,
        "perDay": 20,
    },
    "newGatherPriority": 0,
    "newMix": 0,
    "newPerDayMinimum": 0,
    "newSortOrder": 0,
    "questionAction": 0,
    "replayq": True,
    "rev": {
        "bury": False,
        "ease4": 1.3,
        "hardFactor": 1.2,
        "ivlFct": 1.0,
        "maxIvl": 36500,
        "perDay": 200,
    },
    "reviewOrder": 0,
    "secondsToShowAnswer": 0.0,
    "secondsToShowQuestion": 0.0,
    "sm2Retention": 0.9,
    "stopTimerOnAnswer": False,
    "timer": 0,
    "usn": 0,
    "waitForAudio": True,
    "weightSearch": "",
}


def reviewed_card_as_text(col, ctx):
    """The seeded card reviewed once; ctx["card_text"]: its id as a string (core/anki.cjs statsBatch)."""
    review_card()(col, ctx)
    return {"card_text": str(ctx["cid"])}


def downloaded_deck(col, ctx):
    """ctx["apkg_path"]: the Default deck exported as a package, its note then deleted, as a deck
    downloaded from AnkiWeb that the collection doesn't have yet (services/bluebook.cjs importDeck)."""
    from anki.collection import DeckIdLimit, ExportAnkiPackageOptions

    path = Path(ctx["png_path"]).with_name("bluebook-N5.apkg")
    col.export_anki_package(
        out_path=str(path),
        limit=DeckIdLimit(deck_id=1),
        options=ExportAnkiPackageOptions(
            with_scheduling=False, with_deck_configs=False, with_media=False, legacy=True
        ),
    )
    col.remove_notes([ctx["nid"]])
    return {"apkg_path": str(path)}


ENTRIES = named(
    "MeguLit",
    [
        # core/anki.cjs save: the word is in the deck with another reading, so a new note is allowed.
        case(
            "addNote duplicate allowed, empty fields",
            "addNote",
            {
                "note": {
                    "deckName": "Default",
                    "modelName": "Basic",
                    "fields": {"Front": "犬", "Back": ""},
                    "options": {"allowDuplicate": True},
                    "tags": [
                        "megulit_megumin",
                        "megulit::0f3b6c1d2e4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c",
                    ],
                }
            },
            effects=True,
        ),
        # core/anki.cjs fixReadings: a word without kanji keeps no reading.
        case(
            "updateNoteFields reading cleared",
            "updateNoteFields",
            lambda c: {"note": {"id": c["nid"], "fields": {"Back": ""}}},
            effects=True,
        ),
        case(
            "getReviewsOfCards card ids as strings",
            "getReviewsOfCards",
            lambda c: {"cards": [c["card_text"]]},
            setup=reviewed_card_as_text,
        ),
        case(
            "importPackage downloaded deck",
            "importPackage",
            lambda c: {"path": c["apkg_path"]},
            effects=True,
            setup=downloaded_deck,
        ),
        # services/anki-review.cjs saveDeckLimits: the preset back with new limits, then read again.
        case(
            "saveDeckConfig new limits",
            "saveDeckConfig",
            {
                "config": {
                    **DEFAULT_PRESET,
                    "new": {**DEFAULT_PRESET["new"], "perDay": 30},
                    "rev": {**DEFAULT_PRESET["rev"], "perDay": 300},
                }
            },
            then=(case("getDeckConfig after", "getDeckConfig", {"deck": "Default"}, reads=("",)),),
        ),
    ],
)
