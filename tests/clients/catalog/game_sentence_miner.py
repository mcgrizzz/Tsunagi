"""Catalog entries first sent by Game Sentence Miner (https://github.com/bpwhelan/GameSentenceMiner at 4b9112a6):
its requests that no other entry covers (tests/clients/game_sentence_miner/client.py)."""

from clients.support import case, named

ENTRIES = named(
    "Game Sentence Miner",
    [
        # mining/pipeline.rs: a note with no field to write but tags to add or the overlay tag to remove
        # still goes through anki_edit.rs's updateNoteFields first, with an empty fields object.
        case(
            "updateNoteFields no fields",
            "updateNoteFields",
            lambda c: {"note": {"id": c["nid"], "fields": {}}},
            effects=True,
        ),
    ],
)
