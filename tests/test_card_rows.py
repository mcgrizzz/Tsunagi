"""Card rows are built without per-row validation; this keeps them on the schema.

The adapter names each card's values itself. If a future Anki or a schema edit
makes those rows drift from CardInfo, this fails in CI instead of a client
receiving a different shape.
"""

from tsunagi.shared.schemas.cards import CardInfo


def test_rows_match_card_schema(client, col, answer_cards):
    client.post(
        "/v1/notes",
        json=[
            {
                "noteTypeName": "Basic (and reversed card)",
                "deckName": "Default",
                "fields": {"Front": "食べる", "Back": "to eat"},
            },
            {"noteTypeName": "Basic", "deckName": "Default", "fields": {"Front": "a", "Back": "b"}},
        ],
    )
    col.set_config("fsrs", True)  # answered cards then carry FSRS memory state
    assert answer_cards(2) == 2
    first, second, third = col.find_cards("", order="c.id")
    col.sched.suspend_cards([second])
    col.set_user_flag_for_cards(5, [third])
    card = col.get_card(third)
    card.custom_data = '{"k":1}'
    col.update_card(card)
    # An old scheduler's packed value: 2 steps left, 1 done today above them.
    col.db.execute("update cards set left = 1002 where id = ?", first)

    rows = client.get("/v1/cards").json()["items"]
    assert [row["id"] for row in rows] == [first, second, third]
    for row in rows:
        assert list(row) == list(CardInfo.__fields__), row
        assert CardInfo.parse_obj(row).dict() == row
        live = col.get_card(row["id"])
        # Distinct sources for each position: values map to the right names.
        assert (
            row["note_id"],
            row["deck_id"],
            row["template_index"],
            row["queue"],
            row["due"],
            row["interval"],
            row["reps"],
            row["steps_left"],
        ) == (
            live.nid,
            live.did,
            live.ord,
            live.queue,
            live.due,
            live.ivl,
            live.reps,
            live.left % 1000,
        )
        assert row["fields"] == [
            {"name": n, "value": v, "index": i} for i, (n, v) in enumerate(live.note().items())
        ]
    assert [row["suspended"] for row in rows] == [False, True, False]
    assert rows[0]["steps_left"] == 2
    assert rows[2]["flag"] == 5 and rows[2]["custom_data"] == '{"k":1}'
    assert (
        rows[0]["deck_name"] == "Default"
        and rows[0]["note_type_name"] == "Basic (and reversed card)"
    )
    assert all(isinstance(row["question"], str) and row["question"] for row in rows)
    reviewed = [row for row in rows if row["reps"]]
    assert reviewed and all(
        set(row["memory_state"]) == {"stability", "difficulty"} for row in reviewed
    )
    for row in reviewed:
        assert all(type(v) is float for v in row["memory_state"].values())
        assert all(
            row[key] is None or type(row[key]) is float for key in ("desired_retention", "decay")
        )
        assert row["last_review_time"] is None or type(row["last_review_time"]) is int


def test_name_columns_match_the_card_objects(client, col):
    """deck_name and note_type_name selected alone come from SQL (cards.did,
    notes.mid); they must say what the card and note objects say."""
    col.decks.id("Kanji::Words")
    client.post(
        "/v1/notes",
        json=[
            {
                "noteTypeName": "Basic (and reversed card)",
                "deckName": "Kanji::Words",
                "fields": {"Front": "犬", "Back": "dog"},
            },
            {"noteTypeName": "Basic", "deckName": "Default", "fields": {"Front": "a", "Back": "b"}},
        ],
    )
    cards = client.get(
        "/v1/cards", params={"search": "deck:*", "select": "id,deck_name,note_type_name"}
    ).json()["items"]
    assert len(cards) == 3
    for row in cards:
        card = col.get_card(row["id"])
        assert row == {
            "id": card.id,
            "deck_name": col.decks.name(card.did),
            "note_type_name": card.note().note_type()["name"],
        }
    assert {r["deck_name"] for r in cards} == {"Kanji::Words", "Default"}
    # The full row (the object reader) agrees.
    full = {
        r["id"]: r for r in client.get("/v1/cards", params={"search": "deck:*"}).json()["items"]
    }
    assert all(
        (full[r["id"]]["deck_name"], full[r["id"]]["note_type_name"])
        == (r["deck_name"], r["note_type_name"])
        for r in cards
    )
