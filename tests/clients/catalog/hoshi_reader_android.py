"""Catalog entries first sent by Hoshi Reader Android (https://github.com/HuangAntimony/Hoshi-Reader-Android
at 4ff8210): its requests that no other entry covers (tests/clients/hoshi_reader_android/client.py)."""

from clients.catalog.hoshi_reader import (
    REVERSED,
    first_field,
    other_deck,
    scope,
    sibling_decks,
)
from clients.support import case, named

EVERYTHING = ("",)


def checked(word="犬", deck="Default", model="Basic", options=None):
    """AnkiConnectBackend.isDuplicate: one note, its first field, allowDuplicate false before the scope."""
    n = first_field(word, deck, model, options)
    return {"notes": [{**n, "options": {"allowDuplicate": False, **n["options"]}}]}


ENTRIES = named(
    "Hoshi Reader Android",
    [
        # duplicateStates on every lookup: one request per card format.
        case(
            "canAddNotesWithErrorDetail collection scope",
            "canAddNotesWithErrorDetail",
            checked(deck="Other"),
            reads=EVERYTHING,
            setup=other_deck,
        ),
        case(
            "canAddNotesWithErrorDetail deck scope, duplicate in another deck",
            "canAddNotesWithErrorDetail",
            checked(deck="Other", options=scope("deck")),
            reads=EVERYTHING,
            setup=other_deck,
        ),
        case(
            "canAddNotesWithErrorDetail deck-root, duplicate in a sibling subdeck",
            "canAddNotesWithErrorDetail",
            checked(deck="Default::B", options=scope("deck-root", deck="Default::B")),
            reads=EVERYTHING,
            setup=sibling_decks,
        ),
        case(
            "canAddNotesWithErrorDetail collection scope, all note types",
            "canAddNotesWithErrorDetail",
            checked(model=REVERSED, options=scope("collection", True)),
            reads=EVERYTHING,
        ),
        case(
            "canAddNotesWithErrorDetail deck scope, all note types",
            "canAddNotesWithErrorDetail",
            checked(model=REVERSED, options=scope("deck", True)),
            reads=EVERYTHING,
        ),
        case(
            "canAddNotesWithErrorDetail deck-root, all note types",
            "canAddNotesWithErrorDetail",
            checked(
                deck="Default::B",
                model=REVERSED,
                options=scope("deck-root", True, deck="Default::B"),
            ),
            reads=EVERYTHING,
            setup=sibling_decks,
        ),
    ],
)
