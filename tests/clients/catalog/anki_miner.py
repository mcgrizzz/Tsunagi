"""Catalog entries first sent by Anki Miner (https://github.com/0xzerolight/anki_miner at feeef694):
its requests that no other entry covers (tests/clients/anki_miner/client.py)."""

from clients.support import PNG, case, named

WHOLE = ("",)

# config.py: anki_tags "auto-mined"; the Deck Filter adds its own tag to the copied ones.
TAGS = ["auto-mined"]

# anki_media_store._content_addressed_name: {stem}_{sha1[:12]}{ext}, no folder.
SHOT = "neko_0041_5f1c2e9a7b3d.png"
CLIP = "neko_0041_9a3e7c1d2b4f.mp3"


def clip(col, ctx):
    """A sentence clip next to the seeded picture, for Anki to read by path."""
    path = ctx["png_path"].rsplit("/", 1)[0] + "/clip.mp3"
    with open(path, "wb") as f:
        f.write(PNG)
    return {"clip_path": path}


def mined(front="猫", **over):
    """build_note: the mapped fields, an unfilled one kept as "" (here the media field)."""
    return {
        "deckName": "Default",
        "modelName": "Basic",
        "fields": {"Front": front, "Back": ""},
        "tags": TAGS,
        **over,
    }


def by_path(c, front="猫", **over):
    """_attach_card_media: screenshot and sentence audio as note-level entries, read from their paths."""
    return mined(
        front,
        picture=[{"path": c["png_path"], "filename": SHOT, "fields": ["Back"]}],
        audio=[{"path": c["clip_path"], "filename": CLIP, "fields": ["Back"]}],
        **over,
    )


def probe(front, options):
    """_strip_note_for_probe: the word field alone, the note's own options merged."""
    return {
        "deckName": "Default",
        "modelName": "Basic",
        "fields": {"Front": front},
        "tags": TAGS,
        "options": options,
    }


ALLOW = {"allowDuplicate": True}
ALLOW_IN_DECK = {"allowDuplicate": True, "duplicateScope": "deck"}


def filtered_deck(col, ctx):
    col.decks.id("Filtered")


def one_kind(c, kind, front="猫", **over):
    """by_path for a note with only a screenshot, or only sentence audio."""
    note = by_path(c, front, **over)
    del note["audio" if kind == "picture" else "picture"]
    return note


# (name, the word, options): a new word, or a duplicate the options allow.
PLAIN = ("", "猫", {})
ALLOWED = (", duplicate allowed", "犬", {"options": ALLOW})
IN_DECK = (", duplicate allowed in deck scope", "犬", {"options": ALLOW_IN_DECK})


def one_kind_case(action, kind, variant):
    name, front, over = variant

    def params(c):
        note = one_kind(c, kind, front, **over)
        return {"notes": [note]} if action == "addNotes" else {"note": note}

    return case(
        f"{action} {kind} only by path{name}",
        action,
        params,
        reads=WHOLE,
        effects=True,
        setup=clip,
    )


# Notes with one kind of media, duplicate options on addNote and the after-the-run
# probe, and the deck scope on the checks that allow duplicates.
VARIANTS = [
    one_kind_case(action, kind, variant)
    for action in ("addNotes", "addNote")
    for kind in ("picture", "audio")
    for variant in (PLAIN, ALLOWED, IN_DECK)
]
VARIANTS += [
    case(
        "addNotes duplicate allowed, no media",
        "addNotes",
        {"notes": [mined("犬", options=ALLOW)]},
        reads=WHOLE,
        effects=True,
    )
]
for name, front, over in (ALLOWED, IN_DECK):
    VARIANTS += [
        case(
            f"addNote no media{name}",
            "addNote",
            {"note": mined(front, **over)},
            reads=WHOLE,
            effects=True,
        ),
        case(
            f"addNote picture and audio by path{name}",
            "addNote",
            lambda c, front=front, over=over: {"note": by_path(c, front, **over)},
            reads=WHOLE,
            effects=True,
            setup=clip,
        ),
        case(
            f"canAddNotesWithErrorDetail whole note{name}",
            "canAddNotesWithErrorDetail",
            {"notes": [mined(front, **over)]},
            reads=WHOLE,
        ),
    ]
VARIANTS += [
    case(
        "canAddNotesWithErrorDetail word field, duplicates allowed in deck scope",
        "canAddNotesWithErrorDetail",
        {"notes": [probe("犬", ALLOW_IN_DECK), probe("猫", ALLOW_IN_DECK)]},
        reads=WHOLE,
    ),
    case(
        "canAddNotes word field, duplicates allowed in deck scope",
        "canAddNotes",
        {"notes": [probe("犬", ALLOW_IN_DECK), probe("猫", ALLOW_IN_DECK)]},
        reads=WHOLE,
    ),
    case(
        "canAddNotes word field, deck scope",
        "canAddNotes",
        {
            "notes": [
                probe("犬", {"allowDuplicate": False, "duplicateScope": "deck"}),
                probe("猫", {"allowDuplicate": False, "duplicateScope": "deck"}),
            ]
        },
        reads=WHOLE,
    ),
]


ENTRIES = named(
    "Anki Miner",
    [
        # create_cards_batch (anki_service.py L1500-1590): the duplicate probe, then the batch.
        case(
            "canAddNotesWithErrorDetail duplicate probe, word field only",
            "canAddNotesWithErrorDetail",
            {
                "notes": [
                    probe("犬", {"allowDuplicate": False}),
                    probe("猫", {"allowDuplicate": False}),
                ]
            },
            reads=WHOLE,
        ),
        # Deck Builder (allow_duplicate_cards): the probe keeps the note's deck scope.
        case(
            "canAddNotesWithErrorDetail duplicate probe, deck scope",
            "canAddNotesWithErrorDetail",
            {
                "notes": [
                    probe("犬", {"allowDuplicate": False, "duplicateScope": "deck"}),
                    probe("猫", {"allowDuplicate": False, "duplicateScope": "deck"}),
                ]
            },
            reads=WHOLE,
        ),
        # _validate_notes_addible: words admitted against the scanned vocabulary.
        case(
            "canAddNotesWithErrorDetail duplicates allowed",
            "canAddNotesWithErrorDetail",
            {"notes": [probe("犬", ALLOW), probe("猫", ALLOW)]},
            reads=WHOLE,
        ),
        # _explain_null_slots: whole notes, media left out.
        case(
            "canAddNotesWithErrorDetail whole note, empty field",
            "canAddNotesWithErrorDetail",
            {"notes": [mined("犬")]},
            reads=WHOLE,
        ),
        case(
            "addNotes picture and audio by path",
            "addNotes",
            lambda c: {"notes": [by_path(c)]},
            reads=WHOLE,
            effects=True,
            setup=clip,
        ),
        # Media stored first (Anki can't read the app's files) or none: the note alone.
        case(
            "addNotes empty field, no media",
            "addNotes",
            {"notes": [mined()]},
            reads=WHOLE,
            effects=True,
        ),
        case(
            "addNotes duplicate allowed, picture and audio by path",
            "addNotes",
            lambda c: {"notes": [by_path(c, "犬", options=ALLOW)]},
            reads=WHOLE,
            effects=True,
            setup=clip,
        ),
        case(
            "addNotes duplicate allowed in deck scope, picture and audio by path",
            "addNotes",
            lambda c: {"notes": [by_path(c, "犬", options=ALLOW_IN_DECK)]},
            reads=WHOLE,
            effects=True,
            setup=clip,
        ),
        # deck_filter.apply_deck_filter: another deck's note copied as it is.
        case(
            "addNotes copy into another deck",
            "addNotes",
            {
                "notes": [
                    mined(
                        "犬",
                        deckName="Filtered",
                        tags=["seeded", "anki-miner::deckfilter"],
                        options=ALLOW_IN_DECK,
                    )
                ]
            },
            reads=WHOLE,
            effects=True,
            setup=filtered_deck,
        ),
        # _add_note_alone: a batch Anki refused, one note at a time.
        case(
            "addNote picture and audio by path",
            "addNote",
            lambda c: {"note": by_path(c)},
            reads=WHOLE,
            effects=True,
            setup=clip,
        ),
        *VARIANTS,
    ],
)
