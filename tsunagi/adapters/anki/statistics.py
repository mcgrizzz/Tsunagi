"""
Statistics (6.6) as Anki's Statistics screen counts them. The review days come
from its own graphs data (the backend call the screen makes); today's counts
and the streak are read from the revlog with the same rules (6.170), since
building every graph for them took ~90 ms on 283k reviews. The tests compare
the two on every CI Anki (test_statistics.py), so a change in Anki's rules or
tables fails there. `search` keeps the reviews of the cards it finds; the
empty search is the whole collection.
"""

import time
from typing import Any, Dict, List, Optional, Set

from anki.collection import Collection

from ..ops import as_query_op
from .reviews import _find_cards, _in_clause


def _total(counts: Any) -> int:
    """One day's answers (or milliseconds), every kind together."""
    return counts.learn + counts.relearn + counts.young + counts.mature + counts.filtered


def _graphs(col: Collection, search: str) -> Any:
    try:
        return col._backend.graphs(search=search, days=0)  # 0: all history
    except Exception as e:
        # A malformed search is the client's mistake, a 400, as in find_card_ids.
        if type(e).__name__ in ("SearchError", "InvalidInput"):
            raise ValueError(f"Invalid Anki search: {e}") from e
        raise


# What Anki's statistics count (rslib stats/graphs/today.rs, reviews.rs): learning,
# review, relearning and filtered answers, not the manual (set due date, forget) or
# rescheduled log rows; a review is mature by its lastIvl (21 days or more).
_COUNTED = "type in (0, 1, 2, 3)"
_MATURE = "cast(lastIvl as integer) >= 21"


def _scope(col: Collection, search: str) -> Optional[str]:
    """The revlog condition for `search`, as Anki's statistics read it: every row
    for the empty search (deleted cards' too), else the rows of the cards it
    finds; None when it finds none."""
    if not search.strip():
        return ""
    card_ids = _find_cards(col, search)
    return f" and cid in {_in_clause(card_ids)}" if card_ids else None


def _streak(studied: Set[int]) -> int:
    """Days in a row with reviews up to today; while today has none yet, up to yesterday."""
    day = 0 if 0 in studied else -1
    streak = 0
    while day in studied:
        streak, day = streak + 1, day - 1
    return streak


@as_query_op
def today_statistics(col: Collection, search: str) -> Dict[str, Any]:
    scope = _scope(col, search)
    counts, studied = (0,) * 9, set()
    if scope is not None:
        cutoff = col.sched.day_cutoff
        # Today: answers from the day's start on (today.rs).
        counts = col.db.first(
            f"select count(), sum(time), sum(ease > 1), sum(type = 0), sum(type = 1), sum(type = 2),"
            f" sum(type = 3), sum({_MATURE}), sum({_MATURE} and ease > 1)"
            f" from revlog where id >= ? and {_COUNTED}{scope}",
            (cutoff - 86400) * 1000,
        )
        # Each review's day as the review graph numbers it (reviews.rs): seconds from the
        # next day's start over 86,400, truncated toward zero, as SQLite divides too.
        studied = set(
            col.db.list(
                f"select distinct (id / 1000 - ?) / 86400 from revlog where {_COUNTED}{scope}",
                cutoff,
            )
        )
    reviews, ms, correct, learn, review, relearn, filtered, mature, mature_correct = (
        n or 0 for n in counts
    )
    return {
        "reviews": reviews,
        "duration_ms": ms,
        "correct": correct,
        "learn": learn,
        "review": review,
        "relearn": relearn,
        "filtered": filtered,
        "mature": {"reviews": mature, "correct": mature_correct},
        "streak": _streak(studied),
    }


def _date(col: Collection, offset: int) -> str:
    """Day `offset` (0 today, -1 yesterday) as the date it started."""
    start = col.sched.day_cutoff - 86400 + offset * 86400
    return time.strftime("%Y-%m-%d", time.localtime(start))


@as_query_op
def review_days(
    col: Collection, search: str, wants: Optional[Set[str]] = None
) -> List[Dict[str, Any]]:
    """One row per Anki day with reviews, for GET /v1/review-days."""
    reviews = _graphs(col, search).reviews
    return [
        {
            "date": _date(col, offset),
            "reviews": _total(count),
            "duration_ms": _total(reviews.time[offset]),
            "learn": count.learn,
            "young": count.young,
            "mature": count.mature,
            "relearn": count.relearn,
            "filtered": count.filtered,
        }
        for offset, count in reviews.count.items()
        if _total(count)
    ]
