"""
Review history (the revlog).

Reads, plus one write: insert_reviews, AnkiConnect's insertReviews. The
scheduler is normally the only thing that appends to the revlog, and inserting
rows behind its back discards the undo history and cached study queues (Anki's
own dbproxy behaviour) - the write exists for history imports, not for
recording reviews.
"""

from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from anki.collection import Collection

from ...shared.sql_query import Column, ColumnSource
from ..ops import as_collection_op, as_query_op
from .id_queries import select_ids, select_rows

# Raw review rows are needed here: Anki's GetReviewLogs returns processed
# statistics without all revlog columns (for example, usn). Keep that storage
# dependency in this adapter; prefer Anki APIs when they preserve the data.
# Column order is fixed once here so every query below builds the same row.
COLUMNS = ("id", "cid", "usn", "ease", "ivl", "lastIvl", "factor", "time", "type")
_SELECT = "select " + ", ".join(COLUMNS) + " from revlog"
# ReviewInfo's field names for COLUMNS, in the same order.
_NAMES = (
    "id",
    "card_id",
    "usn",
    "rating",
    "interval",
    "last_interval",
    "ease_factor",
    "duration_ms",
    "type",
)


# Every review field is an integer column: all of them can go into the id query.
REVIEW_SQL = ColumnSource(
    "revlog",
    {name: Column(column, "int") for column, name in zip(COLUMNS, _NAMES, strict=True)},
    select_ids,
    rows=select_rows,
    search_condition=lambda query: review_search_condition(query),
)


def _row(values: Sequence[int], names: Sequence[str] = _NAMES) -> Dict[str, int]:
    # Every revlog column is an integer read from Anki's own table, so rows are
    # built with ReviewInfo's names instead of being validated one by one.
    # tests/test_review_rows.py checks they match the schema on each CI runtime.
    return dict(zip(names, values, strict=True))


def _rows(
    col: Collection, where: str = "", wants: Optional[Set[str]] = None
) -> List[Dict[str, int]]:
    # Read only the requested fields, plus id for paging; None means all of them.
    pairs = [
        (c, n)
        for c, n in zip(COLUMNS, _NAMES, strict=True)
        if wants is None or n == "id" or n in wants
    ]
    names = [n for _, n in pairs]
    sql = (
        "select "
        + ", ".join(c for c, _ in pairs)
        + " from revlog"
        + (f" where {where}" if where else "")
        + " order by id"
    )
    return [_row(r, names) for r in col.db.all(sql)]


def _in_clause(values: Sequence[int]) -> str:
    # Ids are ints we produced, so interpolation is safe here and avoids
    # SQLite's 999-variable ceiling that getReviewsOfCards has to batch around.
    return "(" + ",".join(str(int(v)) for v in values) + ")"


@as_query_op
def all_review_ids(col: Collection) -> List[int]:
    """
    Every revlog id, in review order.

    Ids only, deliberately: a mature collection has hundreds of thousands of
    reviews, and the planner hydrates one page of them at a time. Reading a
    single integer column is what keeps a bare listing cheap.
    """
    return [int(i) for i in col.db.list("select id from revlog order by id")]


@as_query_op
def page_review_ids(col: Collection, after_id: Optional[int], limit: int) -> List[int]:
    """
    The next `limit` revlog ids after `after_id` (None = from the start),
    ascending. The keyset page for GET /v1/reviews: the id column is the
    primary key, so this is an index walk - a bare listing never materializes
    the whole revlog again.
    """
    if after_id is None:
        return [
            int(i) for i in col.db.list("select id from revlog order by id limit ?", int(limit))
        ]
    return [
        int(i)
        for i in col.db.list(
            "select id from revlog where id > ? order by id limit ?", int(after_id), int(limit)
        )
    ]


@as_query_op
def get_reviews_by_ids(
    col: Collection, ids: Sequence[int], wants: Optional[Set[str]] = None
) -> List[Dict[str, int]]:
    if not ids:
        return []
    return _rows(col, f"id in {_in_clause(ids)}", wants)


@as_query_op
def get_reviews_of_cards(
    col: Collection, card_ids: Sequence[int], wants: Optional[Set[str]] = None
) -> List[Dict[str, int]]:
    if not card_ids:
        return []
    return _rows(col, f"cid in {_in_clause(card_ids)}", wants)


def _find_cards(col: Collection, query: str) -> List[int]:
    try:
        return col.find_cards(query)
    except Exception as e:
        # A malformed search is a client error; without this every typo'd
        # search string becomes a 500. Same guard as find_card_ids.
        if type(e).__name__ in ("SearchError", "InvalidInput"):
            raise ValueError(f"Invalid Anki search: {e}") from e
        raise


@as_query_op
def find_review_ids(col: Collection, query: str) -> List[int]:
    """
    Revlog ids for the cards an Anki search matches.

    Anki's search language is about cards and notes, not reviews, so `search`
    means "reviews of the cards this matches" - which is what makes
    `?search=deck:JP` work and gives cardReviews a native home.

    An empty query is the whole collection, and routing that through
    find_cards() only to build a huge IN clause would be pure waste - read the
    revlog directly instead.
    """
    if not query or not query.strip():
        return [int(i) for i in col.db.list("select id from revlog order by id")]
    card_ids = _find_cards(col, query)
    if not card_ids:
        return []
    return [
        int(i)
        for i in col.db.list(
            f"select id from revlog where cid in {_in_clause(card_ids)} order by id"
        )
    ]


@as_query_op
def search_review_rows(
    col: Collection, query: str, wants: Optional[Set[str]] = None
) -> List[Dict[str, int]]:
    """
    Every review find_review_ids would return, read in one query: reviews of
    the cards the search matches (all reviews for the empty query), ascending
    by id. The planner uses this for a complete, unfiltered result.
    """
    if not query or not query.strip():
        return _rows(col, "", wants)
    card_ids = _find_cards(col, query)
    if not card_ids:
        return []
    return _rows(col, f"cid in {_in_clause(card_ids)}", wants)


@as_query_op
def ordered_review_ids(col: Collection, query: str, name: str, descending: bool) -> List[int]:
    """Reviews of the cards a search matches (all reviews for ""), sorted by
    one of their fields; ties in ascending id, as Anki's sorts break them."""
    column = dict(zip(_NAMES, COLUMNS, strict=True))[name]
    where = ""
    if query and query.strip():
        card_ids = _find_cards(col, query)
        if not card_ids:
            return []
        where = f" where cid in {_in_clause(card_ids)}"
    direction = "desc" if descending else "asc"
    return [
        int(i)
        for i in col.db.list(f"select id from revlog{where} order by {column} {direction}, id")
    ]


@as_query_op
def review_search_condition(col: Collection, query: str) -> Tuple[str, List[Any]]:
    """A search as a revlog condition: the reviews of the cards it matches."""
    card_ids = _find_cards(col, query)
    return (f"cid in {_in_clause(card_ids)}" if card_ids else "0"), []


@as_query_op
def current_intervals(col: Collection, ids: Sequence[int]) -> Dict[int, int]:
    """Each card's interval as the card holds it now: what getIntervals
    answers for a card that has no review history (backlog 6.158)."""
    return (
        {
            int(i): int(v)
            for i, v in col.db.all(f"select id, ivl from cards where id in {_in_clause(ids)}")
        }
        if ids
        else {}
    )


@as_query_op
def missing_card_ids(col: Collection, ids: Sequence[int]) -> List[int]:
    """Which of `ids` are not cards."""
    found = (
        set(col.db.list(f"select id from cards where id in {_in_clause(ids)}")) if ids else set()
    )
    return sorted({int(i) for i in ids} - found)


@as_query_op
def existing_review_ids(col: Collection, ids: Sequence[int]) -> List[int]:
    """Which of `ids` are already review rows."""
    return (
        [int(i) for i in col.db.list(f"select id from revlog where id in {_in_clause(ids)}")]
        if ids
        else []
    )


# ====================
# The one write
# ====================


@as_collection_op
def insert_reviews(col: Collection, rows: Sequence[Sequence[Any]]) -> int:
    """
    Insert raw revlog rows, each 9 ints in COLUMNS order (canonical's
    insertReviews tuple order). Parameterized and transactional where
    canonical string-interpolates a single INSERT - all rows land or none do,
    and the commit bumps the collection's modified time so the rows sync.
    """
    clean: List[List[int]] = []
    for i, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or len(row) != len(COLUMNS):
            raise ValueError(
                f"review {i} must have {len(COLUMNS)} values in the order ({', '.join(COLUMNS)})"
            )
        try:
            clean.append([int(v) for v in row])
        except (TypeError, ValueError) as e:
            raise ValueError(f"review {i} has a non-integer value: {e}") from e
    if not clean:
        return 0

    def _insert() -> None:
        sql = (
            "insert into revlog("
            + ",".join(COLUMNS)
            + ") values ("
            + ",".join("?" * len(COLUMNS))
            + ")"
        )
        for row in clean:
            col.db.execute(sql, *row)

    col.db.transact(_insert)
    return len(clean)


# ====================
# Aggregates
# ====================


@as_query_op
def reviews_of_deck(
    col: Collection, deck_name: str, after_id: Any = 0, *, _compat: bool = False
) -> List[List[Any]]:
    """
    Rows for one existing deck, as arrays, excluding its subdecks.

    Missing decks return no rows. The compatibility caller separately owns
    AnkiConnect's create-on-lookup behavior.
    """
    deck = col.decks.by_name(deck_name)
    if deck is None:
        return []
    return [
        list(r)
        for r in col.db.all(
            _SELECT + " where id > ? and cid in (select id from cards where did = ?) order by id",
            after_id if _compat else int(after_id),
            int(deck["id"]),
        )
    ]


@as_query_op
def latest_review_id(col: Collection, deck_name: str) -> int:
    """Newest revlog id in a deck, or 0. Same by-name resolution as above."""
    deck = col.decks.by_name(deck_name)
    if deck is None:
        return 0
    return int(
        col.db.scalar(
            "select max(id) from revlog where cid in (select id from cards where did = ?)",
            int(deck["id"]),
        )
        or 0
    )


# Manual (set due date, forget) and Rescheduled log rows: Anki's statistics
# don't count them as reviews (rslib stats/graphs/today.rs, reviews.rs), and
# neither does AnkiConnect since its rewrite.
_NOT_REVIEWS = (4, 5)


@as_query_op
def reviews_today(col: Collection) -> int:
    """Reviews since the last day rollover, counted as Anki's statistics count them."""
    return int(
        col.db.scalar(
            "select count() from revlog where id >= ? and type not in (?, ?)",
            (col.sched.day_cutoff - 86400) * 1000,
            *_NOT_REVIEWS,
        )
        or 0
    )


@as_query_op
def reviews_by_day(col: Collection) -> List[List[Any]]:
    """
    [[YYYY-MM-DD, count], ...] newest first, counted as Anki's review graph
    counts them: each day runs from one rollover to the next.
    """
    from datetime import date, timedelta

    cutoff = col.sched.day_cutoff
    today = date.fromtimestamp(cutoff - 86400)
    # Integer division truncates toward zero, as Anki's does: the 24 hours
    # before the next rollover are 0 (today), the 24 before those -1.
    return [
        [(today + timedelta(days=day)).isoformat(), count]
        for day, count in col.db.all(
            "select (id / 1000 - ?) / 86400 as day, count() from revlog where type not in (?, ?)"
            " group by day order by day desc",
            cutoff,
            *_NOT_REVIEWS,
        )
    ]


@as_query_op
def collection_stats_html(col: Collection, whole_collection: bool = True) -> str:
    """Anki's own stats report as HTML, for getCollectionStatsHTML."""
    stats = col.stats()
    stats.wholeCollection = bool(whole_collection)
    return stats.report()


@as_query_op
def card_review_map(col: Collection, card_ids: Sequence[int]) -> Dict[int, List[Dict[str, Any]]]:
    """
    {card_id: [review, ...]} for getReviewsOfCards.

    Every requested card gets an entry, empty when it has no reviews, and each
    review omits `cid` - the key already carries it. Canonical's shape.
    """
    keys = COLUMNS[:1] + COLUMNS[2:]  # everything except cid
    out: Dict[int, List[Dict[str, Any]]] = {int(c): [] for c in card_ids}
    if not out:
        return out
    sql = (
        "select cid, "
        + ", ".join(keys)
        + " from revlog where cid in "
        + _in_clause(list(out))
        + " order by id"
    )
    for row in col.db.all(sql):
        out[int(row[0])].append(dict(zip(keys, row[1:], strict=True)))
    return out


# ====================
# Card-oriented revlog reads (AnkiConnect's areDue / getIntervals)
#
# They answer questions about cards rather than about reviews, but they are
# revlog reads, so they live here - one module owns the revlog SQL.
# ====================


def _scoped_card_ids(col: Collection, card_ids: Sequence[int], state: str) -> Set[int]:
    """
    Which of `card_ids` match a search state ("is:new", "is:due", ...) - ONE
    search for the whole batch: `cid:a,b,c` compiles to an indexed
    `c.id in (...)` in Anki's search engine, so this replaces a search PER
    CARD with a single scoped one.
    """
    if not card_ids:
        return set()
    query = "cid:" + ",".join(str(int(c)) for c in card_ids) + " " + state
    return {int(i) for i in col.find_cards(query)}


@as_query_op
def card_intervals(col: Collection, card_ids: Sequence[int], complete: bool = False) -> List[Any]:
    """
    Intervals a card has been given, newest last. 0 for an unseen card -
    including a card put in the review queue without ever being answered.
    """
    ids = [int(c) for c in card_ids]
    new_ids = _scoped_card_ids(col, ids, "is:new")
    ivls: Dict[int, List[int]] = {}
    seen = [c for c in ids if c not in new_ids]
    if seen:
        for cid, ivl in col.db.all(
            "select cid, ivl from revlog where cid in " + _in_clause(seen) + " order by id"
        ):
            ivls.setdefault(int(cid), []).append(int(ivl))
    out: List[Any] = []
    for cid in ids:
        if cid in new_ids:
            out.append(0)
        elif complete:
            out.append(ivls.get(cid, []))
        else:
            out.append(ivls[cid][-1] if ivls.get(cid) else 0)
    return out


@as_query_op
def cards_are_due(col: Collection, card_ids: Sequence[int]) -> List[bool]:
    """
    AnkiConnect areDue, including its revlog-based learning-card branch: an
    interval below -1200 means the card is in intraday learning, where due-ness
    is a wall-clock question the search index cannot answer.

    Three batch reads regardless of how many cards were asked about: one
    is:new search, one grouped revlog query, one is:due search over whatever
    is left. A reviewless non-new card falls through to the is:due search
    and an unknown id defaults to False.
    """
    import time as _time

    ids = [int(c) for c in card_ids]
    new_ids = _scoped_card_ids(col, ids, "is:new")
    last: Dict[int, Any] = {}
    seen = [c for c in ids if c not in new_ids]
    if seen:
        for cid, date, ivl in col.db.all(
            "select cid, id/1000.0, ivl from revlog where cid in "
            + _in_clause(seen)
            + " order by id"
        ):
            last[int(cid)] = (float(date), int(ivl))  # newest row wins
    need_due = [c for c in seen if c not in last or last[c][1] >= -1200]
    due_ids = _scoped_card_ids(col, need_due, "is:due")

    now = _time.time()
    out: List[bool] = []
    for cid in ids:
        if cid in new_ids:
            out.append(True)
        elif cid in last and last[cid][1] < -1200:
            date, ivl = last[cid]
            out.append(date - ivl <= now)
        else:
            out.append(cid in due_ids)
    return out
