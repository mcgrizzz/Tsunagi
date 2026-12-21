"""Catalog entries first sent by Hachidori (https://github.com/bee-san/hachidori at 4d3d126):
its requests that no other entry covers (tests/clients/hachidori/client.py)."""

from clients.catalog.standard import review_card
from clients.support import B64, case, named

READS = ("",)


def hnote(
    front="猫", back="", deck="Default", allow=False, scope="collection", first_only=False, **media
):
    """A note as anki-mining.js prepare builds it: options from anki-duplicates.js ankiNoteOptions,
    the default tag; first_only is the popup's check in scope 'model' (the first field alone)."""
    deck_scope = scope == "deck"
    return {
        "deckName": deck,
        "modelName": "Basic",
        "fields": {"Front": front} if first_only else {"Front": front, "Back": back},
        "options": {
            "allowDuplicate": allow,
            "duplicateScope": scope,
            "duplicateScopeOptions": {
                "deckName": deck if deck_scope else None,
                "checkChildren": deck_scope,
                "checkAllModels": False,
            },
        },
        "tags": ["hachidori"],
        **media,
    }


def inline(filename, field="Back"):
    """anki-media.js attachAnkiAddMedia: a captured file the note's field holds alone."""
    return {"filename": filename, "data": B64, "fields": [field], "deleteExisting": False}


SCREENSHOT = "hachidori-screenshot-0b6a2f6e-5d1c-4a8e-9f3b-2c7d8e1a4b5f.jpg"
SENTENCE_AUDIO = "hachidori-sentence-audio-7c1e9d2a-3b4f-4e6a-8d5c-1f2a3b4c5d6e.mp3"

# anki-index.js lookupQuery for 犬 on Basic's Front, and matureQuery.
LOOKUP = '("note:Basic" "front:犬")'


ENTRIES = named(
    "Hachidori",
    [
        # Settings and each configuration check: anki.js discover, here for the note types alone
        # (word-highlight-note-types.js discover("")).
        case(
            "multi discover, note types alone",
            "multi",
            {
                "actions": [
                    {"action": "deckNames", "params": {}, "version": 6},
                    {"action": "modelNames", "params": {}, "version": 6},
                    {"action": "modelFieldNames", "params": {"modelName": ""}, "version": 6},
                ]
            },
            reads=READS,
            differs=(
                (
                    "Only the error's text: since its rewrite AnkiConnect names its new API's parameter "
                    "({'noteType': {'name': ''}} is not valid ...); the Shim keeps 'model was not found: '"
                ),
                {
                    "<answer>": {
                        "error": None,
                        "result": [
                            {"error": None, "result": ["Default"]},
                            {
                                "error": None,
                                "result": [
                                    "Basic",
                                    "Basic (and reversed card)",
                                    "Basic (optional reversed card)",
                                    "Basic (type in the answer)",
                                    "Cloze",
                                    "Image Occlusion",
                                ],
                            },
                            {"error": "model was not found: ", "result": None},
                        ],
                    }
                },
            ),
        ),
        # A popup's words, candidates and mature ones (anki-index.js liveMatches).
        case(
            "multi findNotes candidates and mature",
            "multi",
            {
                "actions": [
                    {"action": "findNotes", "params": {"query": LOOKUP}, "version": 6},
                    {
                        "action": "findNotes",
                        "params": {"query": LOOKUP + " is:review -is:learn prop:ivl>=21"},
                        "version": 6,
                    },
                ]
            },
            reads=READS,
            setup=review_card(ivl=30),
        ),
        # The popup's check in scope 'model': the first field alone, duplicates not allowed.
        case(
            "canAddNotesWithErrorDetail first field, duplicate and new",
            "canAddNotesWithErrorDetail",
            {"notes": [hnote("犬", first_only=True), hnote("猫", first_only=True)]},
            reads=READS,
        ),
        # Anki's duplicate check (allowDuplicate false) and its add check (true), on the whole note.
        case(
            "canAddNotesWithErrorDetail duplicate and new",
            "canAddNotesWithErrorDetail",
            {"notes": [hnote("犬"), hnote("猫")]},
            reads=READS,
        ),
        case(
            "canAddNotesWithErrorDetail add check",
            "canAddNotesWithErrorDetail",
            {"notes": [hnote("犬", allow=True)]},
            reads=READS,
        ),
        case(
            "canAddNotesWithErrorDetail deck scope, duplicate",
            "canAddNotesWithErrorDetail",
            {"notes": [hnote("犬", scope="deck")]},
            reads=READS,
        ),
        case(
            "canAddNotesWithErrorDetail deck scope, add check",
            "canAddNotesWithErrorDetail",
            {"notes": [hnote("犬", scope="deck", allow=True)]},
            reads=READS,
        ),
        # The fallback for an AnkiConnect without canAddNotesWithErrorDetail (anki-duplicates.js L111-115, L146).
        case(
            "canAddNotes first field, allowed",
            "canAddNotes",
            {
                "notes": [
                    hnote("犬", allow=True, first_only=True),
                    hnote("猫", allow=True, first_only=True),
                ]
            },
            reads=READS,
        ),
        case(
            "canAddNotes first field, not allowed",
            "canAddNotes",
            {"notes": [hnote("犬", first_only=True), hnote("猫", first_only=True)]},
            reads=READS,
        ),
        case(
            "canAddNotes allowed", "canAddNotes", {"notes": [hnote("犬", allow=True)]}, reads=READS
        ),
        case(
            "canAddNotes not allowed",
            "canAddNotes",
            {"notes": [hnote("犬"), hnote("猫")]},
            reads=READS,
        ),
        case(
            "canAddNotes deck scope, allowed",
            "canAddNotes",
            {"notes": [hnote("犬", scope="deck", allow=True)]},
            reads=READS,
        ),
        case(
            "canAddNotes deck scope, not allowed",
            "canAddNotes",
            {"notes": [hnote("犬", scope="deck"), hnote("猫", scope="deck")]},
            reads=READS,
        ),
        # anki-mining.js writeAnkiNote.
        case("addNote scope model", "addNote", {"note": hnote()}, reads=READS, effects=True),
        case(
            "addNote Add anyway",
            "addNote",
            {"note": hnote("犬", allow=True)},
            reads=READS,
            effects=True,
        ),
        case(
            "addNote deck scope, duplicate",
            "addNote",
            {"note": hnote("犬", scope="deck")},
            reads=READS,
            effects=True,
        ),
        case(
            "addNote deck scope, Add anyway",
            "addNote",
            {"note": hnote("犬", scope="deck", allow=True)},
            reads=READS,
            effects=True,
        ),
        # Scope 'model' writes the captured files inline (anki-worker.js prepareAdd).
        case(
            "addNote screenshot inline",
            "addNote",
            {"note": hnote(picture=[inline(SCREENSHOT)])},
            reads=READS,
            effects=True,
        ),
        case(
            "addNote sentence audio and screenshot inline",
            "addNote",
            {"note": hnote(audio=[inline(SENTENCE_AUDIO)], picture=[inline(SCREENSHOT)])},
            reads=READS,
            effects=True,
        ),
    ],
)
