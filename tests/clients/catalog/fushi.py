"""Catalog entries first sent by Fushi (https://github.com/hajisensai/Fushi at 0785cce):
its requests that no other entry covers (tests/clients/fushi/client.py)."""

from clients.support import B64, case, named, note

EVERYTHING = ("",)

MULTI_READS = ("result[*].result", "result[*].error", "error")

REVERSED = "Basic (and reversed card)"


def scope(deck=None):
    """ankiconnect_service.dart _addNoteDuplicateOptions: deck (or the root deck) when named, else collection."""
    if deck is None:
        return {
            "duplicateScope": "collection",
            "duplicateScopeOptions": {"checkChildren": False, "checkAllModels": True},
        }
    return {
        "duplicateScope": "deck",
        "duplicateScopeOptions": {"deckName": deck, "checkChildren": True, "checkAllModels": True},
    }


def mined(dup, deck=None, **over):
    """A note as mineEntry sends it: tag fushi."""
    return {
        "note": {**note(tags=["fushi"], **over), "options": {"allowDuplicate": dup, **scope(deck)}}
    }


def probe(deck=None, **over):
    """isDuplicateForAdd's note: the first field only, no tags, allowDuplicate false."""
    return {
        "notes": [
            {
                "deckName": "Default",
                "modelName": "Basic",
                "fields": {"Front": "犬"},
                "options": {"allowDuplicate": False, **scope(deck)},
                **over,
            }
        ]
    }


def subdeck(col, ctx):
    col.decks.id("Default::Sub")


ENTRIES = named(
    "Fushi",
    [
        # _guardSelfLoop, before writing while its own compatible server is on: an action AnkiConnect lacks.
        case("fushiIdentify", "fushiIdentify", reads=EVERYTHING),
        # isDuplicateForAdd: 'deck root' scope from a subdeck, and the collection across note types.
        case(
            "canAddNotesWithErrorDetail deck root scope from a subdeck",
            "canAddNotesWithErrorDetail",
            probe("Default", deckName="Default::Sub"),
            reads=EVERYTHING,
            setup=subdeck,
        ),
        case(
            "canAddNotesWithErrorDetail collection scope, another note type",
            "canAddNotesWithErrorDetail",
            probe(modelName=REVERSED),
            reads=EVERYTHING,
        ),
        # mineEntry's addNote: the collection scope refused across note types, and each scope allowed.
        case(
            "addNote collection scope, duplicate in another note type",
            "addNote",
            mined(False, modelName=REVERSED),
            reads=EVERYTHING,
        ),
        case(
            "addNote collection scope, duplicate allowed",
            "addNote",
            mined(True),
            reads=EVERYTHING,
            effects=True,
        ),
        case(
            "addNote deck root scope from a subdeck, duplicate",
            "addNote",
            mined(False, "Default", deckName="Default::Sub"),
            reads=EVERYTHING,
            setup=subdeck,
        ),
        case(
            "addNote deck scope, duplicate allowed",
            "addNote",
            mined(True, "Default"),
            reads=EVERYTHING,
            effects=True,
        ),
        # readModelDefinition before each card: modelNames without params, then the model's three reads.
        case(
            "multi read a note type",
            "multi",
            {
                "actions": [
                    {"action": "modelNames", "version": 6},
                    *(
                        {"action": a, "version": 6, "params": {"modelName": "Basic"}}
                        for a in ("modelFieldNames", "modelTemplates", "modelStyling")
                    ),
                ]
            },
            reads=MULTI_READS,
        ),
        # A card's media: which of its files are there, then each one stored.
        case(
            "multi getMediaFilesNames",
            "multi",
            {
                "actions": [
                    {"action": "getMediaFilesNames", "version": 6, "params": {"pattern": name}}
                    for name in ("seed-1.txt", "nope.png")
                ]
            },
            reads=MULTI_READS,
        ),
        case(
            "multi storeMediaFile data",
            "multi",
            {
                "actions": [
                    {
                        "action": "storeMediaFile",
                        "version": 6,
                        "params": {"filename": name, "data": B64},
                    }
                    for name in ("fushi-1.png", "fushi-2.png")
                ]
            },
            reads=MULTI_READS,
            effects=True,
        ),
        # Media dedup's deletes, one of them already gone.
        case(
            "multi deleteMediaFile",
            "multi",
            {
                "actions": [
                    {"action": "deleteMediaFile", "version": 6, "params": {"filename": name}}
                    for name in ("seed-1.txt", "nope.png")
                ]
            },
            reads=MULTI_READS,
            effects=True,
        ),
    ],
)
