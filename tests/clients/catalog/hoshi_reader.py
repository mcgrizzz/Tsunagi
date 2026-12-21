"""Catalog entries first sent by Hoshi Reader (https://github.com/Manhhao/Hoshi-Reader at 0bbdfc2):
its requests that no other entry covers (tests/clients/hoshi_reader/client.py). Hoshi Reader
Desktop and Android build the same duplicate options, so they send most of these too."""

import hashlib

from clients.support import B64, PNG, case, named

EVERYTHING = ("",)

SHA1 = hashlib.sha1(PNG).hexdigest()

REVERSED = "Basic (and reversed card)"


def scope(name, all_models=False, deck="Default"):
    """AnkiManager.duplicateOptions: deck-root is scope deck with the root deck and its children;
    checkAllModels is added to duplicateScopeOptions."""
    out = {"duplicateScope": "collection" if name == "collection" else "deck"}
    options = {}
    if name == "deck-root":
        options = {"deckName": deck.split("::")[0], "checkChildren": True}
    if all_models:
        options["checkAllModels"] = True
    if options:
        out["duplicateScopeOptions"] = options
    return out


def first_field(word="犬", deck="Default", model="Basic", options=None):
    """checkDuplicates: one note per card format, only its first field."""
    return {
        "deckName": deck,
        "modelName": model,
        "fields": {"Front": word},
        "options": options or scope("collection"),
    }


def mined(options=None, allow=False, **over):
    """addNoteAnkiConnect's note: tag hoshi (the format's default), allowDuplicate after the scope."""
    out = {
        "deckName": "Default",
        "modelName": "Basic",
        "fields": {"Front": "猫", "Back": "cat"},
        "options": {**(options or scope("collection")), "allowDuplicate": allow},
        "tags": ["hoshi"],
    }
    out.update(over)
    return {"note": out}


def other_deck(col, ctx):
    col.decks.id("Other")


def sibling_decks(col, ctx):
    """The seeded 犬 in Default::A; mining into Default::B, whose root is Default."""
    col.set_deck([ctx["cid"]], col.decks.id("Default::A"))
    col.decks.id("Default::B")


FIELDS = ["Expression", "Sentence", "Word Audio", "Sentence Audio", "Picture"]


def hoshi_model(col, ctx):
    """A note type with a field for each of the word audio, the sentence audio and the cover."""
    mm = col.models
    m = mm.new("Hoshi")
    for name in FIELDS:
        mm.add_field(m, mm.new_field(name))
    t = mm.new_template("Card 1")
    t["qfmt"], t["afmt"] = "{{Expression}}", "{{FrontSide}}<hr id=answer>{{Sentence}}"
    mm.add_template(m, t)
    mm.add(m)


def media(kind, fields, ext="mp3"):
    """Media as data: hoshi_<kind>_<sha1 of the bytes>.<ext>."""
    return {"data": B64, "filename": f"hoshi_{kind}_{SHA1}.{ext}", "fields": fields}


WORD_AUDIO = media("audio", ["Word Audio"])
SENTENCE_AUDIO = media("sasayaki", ["Sentence Audio"])
COVER = media("cover", ["Picture"], "png")


ENTRIES = named(
    "Hoshi Reader",
    [
        # checkDuplicates on every lookup: one note per card format, each scope setting.
        case(
            "canAddNotesWithErrorDetail collection scope, two formats",
            "canAddNotesWithErrorDetail",
            {"notes": [first_field(deck="Other"), first_field("猫")]},
            reads=EVERYTHING,
            setup=other_deck,
        ),
        case(
            "canAddNotesWithErrorDetail deck scope, duplicate in another deck",
            "canAddNotesWithErrorDetail",
            {"notes": [first_field(deck="Other", options=scope("deck"))]},
            reads=EVERYTHING,
            setup=other_deck,
        ),
        case(
            "canAddNotesWithErrorDetail deck-root, duplicate in a sibling subdeck",
            "canAddNotesWithErrorDetail",
            {
                "notes": [
                    first_field(deck="Default::B", options=scope("deck-root", deck="Default::B"))
                ]
            },
            reads=EVERYTHING,
            setup=sibling_decks,
        ),
        case(
            "canAddNotesWithErrorDetail collection scope, all note types",
            "canAddNotesWithErrorDetail",
            {"notes": [first_field(model=REVERSED, options=scope("collection", True))]},
            reads=EVERYTHING,
        ),
        case(
            "canAddNotesWithErrorDetail deck scope, all note types",
            "canAddNotesWithErrorDetail",
            {"notes": [first_field(model=REVERSED, options=scope("deck", True))]},
            reads=EVERYTHING,
        ),
        case(
            "canAddNotesWithErrorDetail deck-root, all note types",
            "canAddNotesWithErrorDetail",
            {
                "notes": [
                    first_field(
                        deck="Default::B",
                        model=REVERSED,
                        options=scope("deck-root", True, deck="Default::B"),
                    )
                ]
            },
            reads=EVERYTHING,
            setup=sibling_decks,
        ),
        # addNote with the scope settings no other entry sends, refused and allowed.
        case(
            "addNote deck-root, duplicate in a sibling subdeck",
            "addNote",
            mined(
                scope("deck-root", deck="Default::B"),
                deckName="Default::B",
                fields={"Front": "犬", "Back": "dog"},
            ),
            reads=EVERYTHING,
            setup=sibling_decks,
        ),
        case(
            "addNote deck-root, duplicate allowed",
            "addNote",
            mined(
                scope("deck-root", deck="Default::B"),
                True,
                deckName="Default::B",
                fields={"Front": "犬", "Back": "dog"},
            ),
            reads=EVERYTHING,
            effects=True,
            setup=sibling_decks,
        ),
        case(
            "addNote collection scope, all note types, duplicate",
            "addNote",
            mined(
                scope("collection", True), modelName=REVERSED, fields={"Front": "犬", "Back": "dog"}
            ),
            reads=EVERYTHING,
        ),
        case(
            "addNote collection scope, all note types, duplicate allowed",
            "addNote",
            mined(
                scope("collection", True),
                True,
                modelName=REVERSED,
                fields={"Front": "犬", "Back": "dog"},
            ),
            reads=EVERYTHING,
            effects=True,
        ),
        case(
            "addNote deck scope, all note types, duplicate",
            "addNote",
            mined(scope("deck", True), modelName=REVERSED, fields={"Front": "犬", "Back": "dog"}),
            reads=EVERYTHING,
        ),
        case(
            "addNote deck scope, all note types, duplicate allowed",
            "addNote",
            mined(
                scope("deck", True), True, modelName=REVERSED, fields={"Front": "犬", "Back": "dog"}
            ),
            reads=EVERYTHING,
            effects=True,
        ),
        case(
            "addNote deck-root, all note types, duplicate",
            "addNote",
            mined(
                scope("deck-root", True, deck="Default::B"),
                deckName="Default::B",
                modelName=REVERSED,
                fields={"Front": "犬", "Back": "dog"},
            ),
            reads=EVERYTHING,
            setup=sibling_decks,
        ),
        case(
            "addNote deck-root, all note types, duplicate allowed",
            "addNote",
            mined(
                scope("deck-root", True, deck="Default::B"),
                True,
                deckName="Default::B",
                modelName=REVERSED,
                fields={"Front": "犬", "Back": "dog"},
            ),
            reads=EVERYTHING,
            effects=True,
            setup=sibling_decks,
        ),
        # A handlebar with nothing to fill it (no pitch accent, no document title) is sent empty.
        case(
            "addNote empty field",
            "addNote",
            mined(fields={"Front": "猫", "Back": ""}),
            reads=EVERYTHING,
            effects=True,
        ),
        # tags is left out when the format's tags are empty.
        case(
            "addNote no tags",
            "addNote",
            {"note": {k: v for k, v in mined()["note"].items() if k != "tags"}},
            reads=EVERYTHING,
            effects=True,
        ),
        # A field mapped to {audio} or {book-cover} isn't in fields: only the media's fields name it.
        case(
            "addNote word audio into a field it doesn't send",
            "addNote",
            mined(fields={"Front": "猫"}, audio=[media("audio", ["Back"])]),
            reads=EVERYTHING,
            effects=True,
        ),
        case(
            "addNote cover into a field it doesn't send",
            "addNote",
            mined(fields={"Front": "猫"}, picture=[media("cover", ["Back"], "png")]),
            reads=EVERYTHING,
            effects=True,
        ),
        case(
            "addNote word audio, sentence audio and cover",
            "addNote",
            mined(
                modelName="Hoshi",
                fields={"Expression": "猫", "Sentence": "<b>猫</b>がいる。"},
                audio=[WORD_AUDIO, SENTENCE_AUDIO],
                picture=[COVER],
            ),
            reads=EVERYTHING,
            effects=True,
            setup=hoshi_model,
        ),
    ],
)
