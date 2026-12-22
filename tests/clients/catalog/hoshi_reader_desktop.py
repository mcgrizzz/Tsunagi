"""Catalog entries first sent by Hoshi Reader Desktop (https://github.com/Manhhao/Hoshi-Reader-Desktop
at aa45b02): its requests that no other entry covers (tests/clients/hoshi_reader_desktop/client.py)."""

from clients.catalog.hoshi_reader import (
    COVER,
    SENTENCE_AUDIO,
    WORD_AUDIO,
    hoshi_model,
    media,
    mined,
)
from clients.support import case, named

EVERYTHING = ("",)

# anki_mine: a field mapped to {audio}, {sasayaki-audio} or {book-cover} is sent empty,
# the media appended to it.
EMPTIED = {
    "Expression": "猫",
    "Sentence": "<b>猫</b>がいる。",
    "Word Audio": "",
    "Sentence Audio": "",
    "Picture": "",
}


def cover_by_path(c):
    """local_anki (the URL's host is localhost, 127.0.0.1 or ::1): the cover file's path in the app's data."""
    return {"path": c["png_path"], "filename": COVER["filename"], "fields": ["Picture"]}


def overwrite(c, tags=("hoshi",), **over):
    """'Overwrite' duplicates: findNotes' newest id, the whole note plus id, allowDuplicate true, tags always."""
    note = mined(allow=True, fields={"Front": "犬", "Back": "dog; hound"})["note"]
    return {"note": {**note, "id": c["nid"], "tags": list(tags), **over}}


ENTRIES = named(
    "Hoshi Reader Desktop",
    [
        case(
            "addNote word audio into its emptied field",
            "addNote",
            mined(fields={"Front": "猫", "Back": ""}, audio=[media("audio", ["Back"])]),
            reads=EVERYTHING,
            effects=True,
        ),
        case(
            "addNote cover by path",
            "addNote",
            lambda c: mined(modelName="Hoshi", fields=EMPTIED, picture=[cover_by_path(c)]),
            reads=EVERYTHING,
            effects=True,
            setup=hoshi_model,
        ),
        case(
            "addNote word audio, sentence audio and cover by path",
            "addNote",
            lambda c: mined(
                modelName="Hoshi",
                fields=EMPTIED,
                audio=[WORD_AUDIO, SENTENCE_AUDIO],
                picture=[cover_by_path(c)],
            ),
            reads=EVERYTHING,
            effects=True,
            setup=hoshi_model,
        ),
        # A URL to another host: the cover as data.
        case(
            "addNote word audio, sentence audio and cover as data",
            "addNote",
            mined(
                modelName="Hoshi",
                fields=EMPTIED,
                audio=[WORD_AUDIO, SENTENCE_AUDIO],
                picture=[COVER],
            ),
            reads=EVERYTHING,
            effects=True,
            setup=hoshi_model,
        ),
        # Overwrite: updateNote with deckName, modelName and options, which it ignores.
        case("updateNote overwrite", "updateNote", overwrite, reads=EVERYTHING, effects=True),
        # No tags in the format: tags [] clears the note's tags.
        case(
            "updateNote overwrite, no tags",
            "updateNote",
            lambda c: overwrite(c, ()),
            reads=EVERYTHING,
            effects=True,
        ),
        # Empty fields are dropped, except those the media fill.
        case(
            "updateNote overwrite with word audio",
            "updateNote",
            lambda c: overwrite(
                c, fields={"Front": "犬", "Back": ""}, audio=[media("audio", ["Back"])]
            ),
            reads=EVERYTHING,
            effects=True,
        ),
    ],
)
