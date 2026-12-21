"""Catalog entries first sent by Jiten (https://github.com/Sirush/Jiten at fe383fc):
its requests that no other entry covers (tests/clients/jiten/client.py)."""

from clients.support import case, named

FIELDS = [
    "cardId",
    "due",
    "queue",
    "type",
    "interval",
    "factor",
    "reps",
    "lapses",
    "mod",
    "flags",
    "fields",
    "modelName",
    "deckName",
]


ENTRIES = named(
    "Jiten",
    [
        # Connect: decks (yanki-connect), then the two capability probes (ankiInvoke).
        case("cardsInfo fields filter probe", "cardsInfo", {"cards": [], "fields": FIELDS}),
        case("getReviewsOfCards probe", "getReviewsOfCards", {"cards": []}),
        # Import, when the probe passed: each chunk of up to 2000 cards with only those fields.
        case(
            "cardsInfo with the fields filter",
            "cardsInfo",
            lambda c: {"cards": [c["cid"]], "fields": FIELDS},
            reads=(
                "error",
                "result[0]~keys",
                "result[0].queue",
                "result[0].mod~type",
                "result[0].fields~keys",
            ),
        ),
        # Media: batches through multi (versioned inner actions), a single file for previews,
        # and version as a liveness probe after a transport failure.
        case(
            "multi retrieveMediaFile",
            "multi",
            {
                "actions": [
                    {"action": "retrieveMediaFile", "version": 6, "params": {"filename": name}}
                    for name in ["seed-1.txt", "missing.png"]
                ]
            },
        ),
    ],
)
