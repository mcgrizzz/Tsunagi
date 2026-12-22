"""
Wire-shape golden tests for the AnkiConnect stats actions, quoted from
canonical (git.sr.ht/~foosoft/anki-connect).

The two result shapes are easy to confuse and clients depend on both:
cardReviews returns ARRAYS in revlog column order, getReviewsOfCards returns a
map of card id to objects.
"""

import pytest

from tsunagi.http.compat import actions  # noqa: F401  (registers the handlers)

# revlog column order, as canonical returns it from cardReviews
ID, CID, USN, EASE, IVL, LAST_IVL, FACTOR, TIME, TYPE = range(9)


def rpc(client, action, params=None, version=6):
    body = {"action": action, "version": version}
    if params is not None:
        body["params"] = params
    return client.post("/", json=body).json()


def add_note(client, front, deck="Default"):
    return rpc(
        client,
        "addNote",
        {"note": {"deckName": deck, "modelName": "Basic", "fields": {"Front": front, "Back": "x"}}},
    )["result"]


@pytest.fixture()
def reviewed(client, col, answer_cards):
    """Two answered cards in JP, one untouched card in Other."""
    rpc(client, "createDeck", {"deck": "JP"})
    rpc(client, "createDeck", {"deck": "Other"})
    for front in ("犬", "猫"):
        add_note(client, front, deck="JP")
    add_note(client, "馬", deck="Other")
    col.decks.select(col.decks.by_name("JP")["id"])
    assert answer_cards(2) == 2
    return client


class TestCounts:
    def test_reviewed_today(self, reviewed):
        assert rpc(reviewed, "getNumCardsReviewedToday")["result"] == 2

    def test_reviewed_today_on_empty_collection(self, client):
        assert rpc(client, "getNumCardsReviewedToday")["result"] == 0

    def test_reviewed_by_day(self, reviewed):
        result = rpc(reviewed, "getNumCardsReviewedByDay")["result"]
        assert len(result) == 1
        (day, count) = result[0]
        assert count == 2
        assert len(day) == 10 and day[4] == "-" and day[7] == "-"  # YYYY-MM-DD

    def test_reviewed_by_day_is_empty_without_reviews(self, client):
        assert rpc(client, "getNumCardsReviewedByDay")["result"] == []

    def test_rescheduling_is_not_a_review(self, reviewed, col):
        # As Anki's statistics count, and AnkiConnect since its rewrite: set due
        # date and forget leave revlog rows (Manual, Rescheduled) that aren't reviews.
        cid = col.find_cards('"deck:Other"')[0]
        col.sched.set_due_date([cid], "3")
        col.sched.schedule_cards_as_new([cid], restore_position=True, reset_counts=False)
        assert col.db.scalar("select count() from revlog where type in (4, 5)") >= 2
        assert rpc(reviewed, "getNumCardsReviewedToday")["result"] == 2
        assert [count for _day, count in rpc(reviewed, "getNumCardsReviewedByDay")["result"]] == [2]

    def test_a_day_runs_from_rollover_to_rollover(self, reviewed, col):
        from datetime import date, timedelta

        cutoff = col.sched.day_cutoff
        today = date.fromtimestamp(cutoff - 86400)
        cid = col.find_cards('"deck:Other"')[0]
        # One second before today began: yesterday, whatever the clock's date.
        col.db.execute(
            "insert into revlog values (?, ?, -1, 3, 1, 0, 2500, 1000, 1)",
            (cutoff - 86400 - 1) * 1000,
            cid,
        )
        assert rpc(reviewed, "getNumCardsReviewedByDay")["result"] == [
            [today.isoformat(), 2],
            [(today - timedelta(days=1)).isoformat(), 1],
        ]
        assert rpc(reviewed, "getNumCardsReviewedToday")["result"] == 2


class TestCollectionStatsHTML:
    def test_returns_html(self, reviewed):
        result = rpc(reviewed, "getCollectionStatsHTML")["result"]
        assert isinstance(result, str) and "<" in result

    def test_whole_collection_flag_is_accepted(self, reviewed):
        assert rpc(reviewed, "getCollectionStatsHTML", {"wholeCollection": False})["error"] is None


class TestCardReviews:
    def test_rows_are_arrays_in_revlog_order(self, reviewed):
        rows = rpc(reviewed, "cardReviews", {"deck": "JP", "startID": 0})["result"]
        assert len(rows) == 2
        row = rows[0]
        assert isinstance(row, list) and len(row) == 9
        assert row[EASE] == 3  # "good"
        assert row[ID] > 1_500_000_000_000  # epoch ms

    def test_start_id_is_exclusive(self, reviewed):
        rows = rpc(reviewed, "cardReviews", {"deck": "JP", "startID": 0})["result"]
        newer = rpc(reviewed, "cardReviews", {"deck": "JP", "startID": rows[0][ID]})["result"]
        assert [r[ID] for r in newer] == [rows[1][ID]]

    def test_scoped_to_the_deck(self, reviewed):
        assert rpc(reviewed, "cardReviews", {"deck": "Other", "startID": 0})["result"] == []

    def test_unknown_deck_is_created_only_by_shim(self, reviewed):
        from tsunagi.adapters.anki.reviews import reviews_of_deck

        assert reviews_of_deck("NoSuchDeck", 0) == []
        assert "NoSuchDeck" not in rpc(reviewed, "deckNames")["result"]
        assert rpc(reviewed, "cardReviews", {"deck": "NoSuchDeck", "startID": 0})["result"] == []
        assert "NoSuchDeck" in rpc(reviewed, "deckNames")["result"]


class TestLatestReviewID:
    def test_returns_the_newest_id(self, reviewed):
        rows = rpc(reviewed, "cardReviews", {"deck": "JP", "startID": 0})["result"]
        assert rpc(reviewed, "getLatestReviewID", {"deck": "JP"})["result"] == rows[-1][ID]

    def test_zero_without_reviews(self, reviewed):
        assert rpc(reviewed, "getLatestReviewID", {"deck": "Other"})["result"] == 0

    def test_unknown_deck_is_created_only_by_shim(self, reviewed):
        from tsunagi.adapters.anki.reviews import latest_review_id

        assert latest_review_id("Nope") == 0
        assert "Nope" not in rpc(reviewed, "deckNames")["result"]
        assert rpc(reviewed, "getLatestReviewID", {"deck": "Nope"})["result"] == 0
        assert "Nope" in rpc(reviewed, "deckNames")["result"]


class TestGetReviewsOfCards:
    def _cards(self, client, deck):
        return rpc(client, "findCards", {"query": f"deck:{deck}"})["result"]

    def test_maps_card_id_to_its_reviews(self, reviewed):
        (cid, *_) = self._cards(reviewed, "JP")
        result = rpc(reviewed, "getReviewsOfCards", {"cards": [cid]})["result"]
        # JSON object keys are strings, so the card id comes back as one.
        (reviews,) = result.values()
        assert len(reviews) == 1
        assert reviews[0]["ease"] == 3
        # The key already carries the card id, so the review omits it.
        assert set(reviews[0]) == {"id", "usn", "ease", "ivl", "lastIvl", "factor", "time", "type"}

    def test_every_requested_card_gets_an_entry(self, reviewed):
        unreviewed = self._cards(reviewed, "Other")[0]
        reviewed_cid = self._cards(reviewed, "JP")[0]
        result = rpc(reviewed, "getReviewsOfCards", {"cards": [reviewed_cid, unreviewed]})["result"]
        assert len(result) == 2
        assert result[str(unreviewed)] == []

    def test_empty_input(self, reviewed):
        assert rpc(reviewed, "getReviewsOfCards", {"cards": []})["result"] == {}


class TestInsertReviews:
    def test_returns_null_and_rows_land(self, reviewed):
        cid = rpc(reviewed, "findCards", {"query": "deck:Other"})["result"][0]
        resp = rpc(
            reviewed,
            "insertReviews",
            {
                "reviews": [
                    [1700000000000, cid, -1, 3, 1, 0, 2500, 4000, 1],
                    [1700000000001, cid, -1, 4, 3, 1, 2500, 2000, 1],
                ]
            },
        )
        assert resp == {"result": None, "error": None}
        got = rpc(reviewed, "getReviewsOfCards", {"cards": [cid]})["result"]
        rows = got[str(cid)]
        assert [(r["id"], r["ease"], r["time"]) for r in rows] == [
            (1700000000000, 3, 4000),
            (1700000000001, 4, 2000),
        ]

    def test_empty_list_is_a_null_noop(self, reviewed):
        assert rpc(reviewed, "insertReviews", {"reviews": []}) == {"result": None, "error": None}

    def test_wrong_length_row_is_an_error(self, reviewed):
        cid = rpc(reviewed, "findCards", {"query": "deck:Other"})["result"][0]
        resp = rpc(
            reviewed, "insertReviews", {"reviews": [[1700000000000, cid, -1, 3, 1, 0, 2500, 4000]]}
        )  # 8 of 9
        assert resp["result"] is None
        assert "9" in resp["error"]

    def test_duplicate_review_id_is_an_error(self, reviewed):
        cid = rpc(reviewed, "findCards", {"query": "deck:Other"})["result"][0]
        row = [1700000000000, cid, -1, 3, 1, 0, 2500, 4000, 1]
        assert rpc(reviewed, "insertReviews", {"reviews": [row]})["error"] is None
        resp = rpc(reviewed, "insertReviews", {"reviews": [row]})
        assert resp["result"] is None and resp["error"]
