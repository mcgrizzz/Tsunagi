"""AnkiConnect card actions.

Shared native adapters handle ordinary reads. Compatibility collection operations
preserve raw arguments, legacy scheduling behavior and upstream error order.
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from ....adapters.anki.cards import (
    RISKY_CARD_COLUMNS,
    cards_mod_times,
    cards_suspended,
    get_cards_by_ids,
    raw_left_and_flags,
    set_card_values,
)
from ....adapters.anki.compat import raw_id_list
from ....adapters.anki.reviews import (
    card_intervals,
    cards_are_due,
    current_intervals,
    missing_card_ids,
)
from ..registry import registry


class CardsParams(BaseModel):
    cards: Any = ...


class CardsInfoParams(BaseModel):
    # The compatibility boundary must not coerce strings, floats or booleans.
    cards: Any = ...


class CardsInfoFieldsParams(CardsInfoParams):
    fields: Any = None  # the record's names to return (AnkiConnect 0a5be02)


class DueParams(BaseModel):
    cards: Any


class CardParams(BaseModel):
    card: Any = ...


class SuspendParams(BaseModel):
    cards: Any = ...
    suspend: Any = True


class SetEaseFactorsParams(BaseModel):
    cards: Any = ...
    easeFactors: Any = ...


class GetIntervalsParams(BaseModel):
    cards: Any
    complete: Any = False


class SetDueDateParams(BaseModel):
    cards: Any = ...
    days: Any = ...


def _object_ids(values):
    from ....adapters.anki.compat import validate_object_ids

    ids = raw_id_list(values)
    if any(type(value) is not int for value in ids):
        return validate_object_ids(ids)
    return ids


@registry.register("getEaseFactors", params=CardsParams, permission="read:cards")
def ac_getEaseFactors(p: CardsParams) -> List[Optional[int]]:
    from ....adapters.anki.compat import read_ease_factors_raw

    return read_ease_factors_raw(p.cards)


@registry.register("setEaseFactors", params=SetEaseFactorsParams, permission="write:cards")
def ac_setEaseFactors(p: SetEaseFactorsParams) -> List[bool]:
    from ....adapters.anki.compat import set_raw_ease_factors

    result, error = set_raw_ease_factors(p.cards, p.easeFactors)
    if error is not None:
        raise ValueError(error)
    return result


@registry.register("suspend", params=SuspendParams, permission="write:cards")
def ac_suspend(p: SuspendParams) -> bool:
    from ....adapters.anki.compat import suspend_cards_raw

    return suspend_cards_raw(p.cards, p.suspend)


@registry.register("unsuspend", params=CardsInfoParams, permission="write:cards")
def ac_unsuspend(p: CardsInfoParams) -> None:
    # Upstream discards suspend's return value.
    ac_suspend(SuspendParams(cards=p.cards, suspend=False))


@registry.register("suspended", params=CardParams, permission="read:cards")
def ac_suspended(p: CardParams) -> bool:
    from ....adapters.anki.compat import read_suspended_raw

    return read_suspended_raw([p.card])[0]


@registry.register("areSuspended", params=CardsInfoParams, permission="read:cards")
def ac_areSuspended(p: CardsInfoParams) -> List[Optional[bool]]:
    from ....adapters.anki.compat import read_suspended_raw

    ids = raw_id_list(p.cards)
    if all(type(cid) is int and cid != 0 for cid in ids):
        return cards_suspended(ids)
    return read_suspended_raw(ids, missing_ok=True)


@registry.register("areDue", params=DueParams, permission="read:cards")
def ac_areDue(p: DueParams) -> List[bool]:
    try:
        ids = raw_id_list(p.cards)
        if any(type(cid) is not int or not 0 <= cid < 2**63 for cid in ids):
            from ....adapters.anki.compat import raw_card_schedule

            return raw_card_schedule(ids, due=True)
        _refuse_missing(ids)
        return cards_are_due(ids)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc


def _refuse_missing(ids: List[int]) -> None:
    # AnkiConnect fails with "list index out of range" on a card that doesn't
    # exist, and on a card with no review history; that one now gets an answer
    # from its current state, and this one an error naming it (backlog 6.158).
    missing = set(missing_card_ids(ids))
    for cid in ids:
        if cid in missing:
            raise ValueError(f"Card was not found: {cid}")


@registry.register("getIntervals", params=GetIntervalsParams, permission="read:cards")
def ac_getIntervals(p: GetIntervalsParams) -> List[Any]:
    try:
        ids = raw_id_list(p.cards)
        if any(type(cid) is not int or not 0 <= cid < 2**63 for cid in ids):
            from ....adapters.anki.compat import raw_card_schedule

            return raw_card_schedule(ids, complete=p.complete)
        histories = card_intervals(ids, True)
        if p.complete:
            return histories
        _refuse_missing(ids)
        now = current_intervals(
            [cid for cid, history in zip(ids, histories, strict=True) if history == []]
        )
        return [
            (history[-1] if history else now[cid]) if isinstance(history, list) else history
            for cid, history in zip(ids, histories, strict=True)
        ]
    except TypeError as exc:
        raise ValueError(str(exc)) from exc


@registry.register("cardsToNotes", params=CardsParams, permission="read:cards")
def ac_cardsToNotes(p: CardsParams) -> List[int]:
    from ....adapters.anki.compat import notes_of_cards_raw

    return notes_of_cards_raw(p.cards)


@registry.register("cardsModTime", params=CardsInfoParams, permission="read:cards")
def ac_cardsModTime(p: CardsInfoParams) -> List[Dict[str, Any]]:
    return cards_mod_times(_object_ids(p.cards))


# What each name in cardsInfo's record reads - notably NOT retrievability,
# whose build is a per-card FSRS stats call the response would just discard.
# left and flags come from raw_left_and_flags.
_CARDS_INFO_READS = {
    "cardId": "id",
    "fields": "fields",
    "fieldOrder": "template_index",
    "question": "question",
    "answer": "answer",
    "modelName": "note_type_name",
    "ord": "template_index",
    "deckName": "deck_name",
    "css": "css",
    "factor": "ease_factor",
    "interval": "interval",
    "note": "note_id",
    "type": "type",
    "queue": "queue",
    "due": "due",
    "reps": "reps",
    "lapses": "lapses",
    "mod": "modified",
    "nextReviews": "next_reviews",
}
_CARDS_INFO_WANTS = set(_CARDS_INFO_READS.values())


@registry.register("cardsInfo", params=CardsInfoFieldsParams, permission="read:cards")
def ac_cardsInfo(p: CardsInfoFieldsParams) -> List[Dict[str, Any]]:
    if p.fields is not None and not (
        isinstance(p.fields, list) and all(isinstance(name, str) for name in p.fields)
    ):
        raise ValueError("fields must be a list of card record field names.")
    if p.cards is None:
        raise ValueError("'NoneType' object is not iterable")
    ids = _object_ids(p.cards)
    # `fields` keeps only those names, and what isn't asked for isn't read:
    # no render, note or next reviews unless a name needs them, as upstream.
    keep = None if p.fields is None else set(p.fields)
    wants = (
        _CARDS_INFO_WANTS
        if keep is None
        else {"id"} | {_CARDS_INFO_READS[n] for n in keep if n in _CARDS_INFO_READS}
    )
    # Anki treats get_card(0) as constructing an unsaved card. Upstream catches
    # its missing-note error and returns an empty object at that input position.
    by_id = {c.id: c for c in get_cards_by_ids([cid for cid in ids if cid], wants)}
    raw = (
        raw_left_and_flags(list(by_id))
        if by_id and (keep is None or keep & {"left", "flags"})
        else {}
    )
    out: List[Dict[str, Any]] = []
    for cid in ids:
        card = by_id.get(int(cid))
        if card is None:
            out.append({})  # keep input/output positions aligned
            continue
        fields = {f.name: {"value": f.value, "order": f.index} for f in (card.fields or [])}
        record = {
            "cardId": card.id,
            "fields": fields,
            "fieldOrder": card.template_index,
            "question": card.question,
            "answer": card.answer,
            "modelName": card.note_type_name,
            "ord": card.template_index,
            "deckName": card.deck_name,
            "css": card.css,
            # 10x the ease percentage: 310% is reported as 3100.
            "factor": card.ease_factor,
            "interval": card.interval,
            "note": card.note_id,
            "type": card.type,
            "queue": card.queue,
            "due": card.due,
            "reps": card.reps,
            "lapses": card.lapses,
            "left": raw.get(card.id, {}).get("left"),
            "mod": card.modified,
            "nextReviews": card.next_reviews or [],
            "flags": raw.get(card.id, {}).get("flags"),
        }
        out.append(record if keep is None else {k: v for k, v in record.items() if k in keep})
    return out


@registry.register("forgetCards", params=CardsInfoParams, permission="write:cards")
def ac_forgetCards(p: CardsInfoParams) -> None:
    from ....adapters.anki.compat import reschedule_cards_raw

    reschedule_cards_raw(p.cards, "forget")


@registry.register("relearnCards", params=CardsInfoParams, permission="write:cards")
def ac_relearnCards(p: CardsInfoParams) -> None:
    from ....adapters.anki.compat import reschedule_cards_raw

    reschedule_cards_raw(p.cards, "relearn")


@registry.register("setDueDate", params=SetDueDateParams, permission="write:cards")
def ac_setDueDate(p: SetDueDateParams) -> bool:
    from ....adapters.anki.compat import reschedule_cards_raw

    reschedule_cards_raw(p.cards, "due", p.days)
    return True


class AnswerCardsParams(BaseModel):
    answers: Any = ...


@registry.register("answerCards", params=AnswerCardsParams, permission="write:cards")
def ac_answerCards(p: AnswerCardsParams) -> List[bool]:
    from ....adapters.anki.compat import answer_cards_raw

    result, error = answer_cards_raw(p.answers)
    if error is not None:
        raise ValueError(error)
    return result


@registry.register("setSpecificValueOfCard", permission="write:cards")
def ac_setSpecificValueOfCard(params: Dict[str, Any]) -> Any:
    """
    Canonical's return ladder, quirks and all: every input problem is a bare
    False, success is [True], and a failure while writing is [[False, "err"]].
    Raw params on purpose - the False branches need type checks, not
    validation errors.
    """
    card = params.get("card")
    keys = params.get("keys")
    new_values = params.get("newValues")
    if isinstance(card, list):
        return False
    if not isinstance(keys, list) or not isinstance(new_values, list):
        return False
    if len(new_values) != len(keys):
        return False
    # Canonical tests `warning_check is False` - literally. A null or 0 slips
    # past the guard there, so it does here too.
    if params.get("warning_check", False) is False:
        if any(key in RISKY_CARD_COLUMNS for key in keys):
            return False
    try:
        set_card_values(card, dict(zip(keys, new_values, strict=True)))
        return [True]
    except Exception as e:
        return [[False, str(e)]]
