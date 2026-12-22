import time
from typing import Any, Callable, List, Optional

from fastapi import Body, HTTPException
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError as PydanticValidationError

from ...adapters.anki.cards import (
    BATCH_VERBS,
    CARD_SQL,
    NOTE_WANTS,
    RENDER_WANTS,
    RISKY_CARD_COLUMNS,
    answer_cards,
    batch_cards,
    bury_cards,
    change_deck,
    delete_empty_cards,
    find_card_ids,
    forget_cards,
    get_card_rows_by_ids,
    get_cards_of_notes,
    page_card_ids,
    plan_empty_cards,
    reposition_cards,
    set_card_values,
    set_due_date,
    set_ease_factors,
    set_flag,
    set_memory_states,
    suspend_cards,
    unbury_cards,
    unsuspend_cards,
)
from ...adapters.anki.sorting import CARD_SORTS, find_sorted, sort_names
from ...shared.errors import (
    ResourceNotFoundError,
    ValidationError,
    field_loc,
    handle_mutation_errors,
)
from ...shared.permissions import current_denial, permitted, requires
from ...shared.planning import IndexSpec, OrderSpec, SearchSpec, SourceCaps
from ...shared.route_factory import create_resource_routes, make_id_getter
from ...shared.schemas.cards import (
    AnswerRequest,
    BatchRequest,
    BatchResult,
    CardIds,
    CardInfo,
    ChangeDeckRequest,
    EmptyCardsRequest,
    EmptyCardsResult,
    ForgetRequest,
    RepositionRequest,
    SetCardValuesRequest,
    SetDueDateRequest,
    SetEaseRequest,
    SetFlagRequest,
    SetMemoryStateRequest,
)
from ...shared.schemas.wrappers import VerbResult


def _int_id(v: Any) -> Any:
    return int(v) if isinstance(v, (int, str)) and str(v).isdigit() else None


caps = SourceCaps(
    # ID discovery stays paginated; scalar hydration reads bounded SQL batches.
    indices=[
        IndexSpec(path=("id",), fetch_values=get_card_rows_by_ids, coerce=_int_id),
        IndexSpec(path=("note_id",), fetch_values=get_cards_of_notes, coerce=_int_id),
    ],
    # page_ids: bare and where-filtered listings walk the cards primary key
    # keyset-style instead of materializing every card id per page request.
    search=SearchSpec(
        find_ids=find_card_ids,
        hydrate=get_card_rows_by_ids,
        page_ids=page_card_ids,
        reads=("notes", "decks", "note_types", "tags"),
    ),
    # where clauses on card columns go into the id query (backlog 9.13).
    sql=CARD_SQL,
    # order= uses Anki's Browser sorts (backlog 8.1).
    order=OrderSpec(
        names=lambda: sort_names(False),
        documented=CARD_SORTS,
        ordered_ids=lambda query, name, desc: find_sorted(query, name, desc, False),
    ),
    expensive_groups=(
        NOTE_WANTS,
        RENDER_WANTS,
        frozenset({"next_reviews"}),
        frozenset({"retrievability"}),
    ),
    # No MutationCaps: cards aren't created or deleted directly - they're
    # generated from notes by a notetype's templates. Everything a caller can
    # legitimately change about a card is a scheduling verb below.
)

# Query: GET /v1/cards (?search=...), POST /v1/cards/query
router = create_resource_routes(
    path="/v1/cards",
    caps=caps,
    row_model=CardInfo,
    id_getter=make_id_getter("id"),
    resource_name="card",
    resource_plural="cards",
    permission_resource="cards",
    tag="Cards",
    description="Cards are generated from notes by a note type's templates. Use `search` for Anki query syntax; scheduling changes go through the verb routes.",
)


def _verb(
    path: str,
    summary: str,
    description: str,
    permission: str = "write:cards",
    because: Optional[str] = None,
) -> Callable:
    """
    Register a batch scheduling route.

    A REST deviation on purpose: these are operations on a set of cards, not
    edits to one card's representation, and doing them one PATCH at a time
    would mean one undo entry (and one op) per card. Same `resource:verb`
    convention as POST /v1/notes:check.
    """

    def decorate(fn: Callable) -> Callable:
        operation_id = "cards" + "".join(p.capitalize() for p in path.split("-"))
        return router.post(
            f"/v1/cards:{path}",
            response_model=VerbResult,
            summary=summary,
            description=description,
            tags=["Cards"],
            operation_id=operation_id,
            openapi_extra=requires(permission, because=because),
        )(handle_mutation_errors(path)(fn))

    return decorate


def _result(affected: Any, start: float) -> VerbResult:
    return VerbResult(
        affected=int(affected),
        stats={"duration_ms": round((time.perf_counter() - start) * 1000, 3)},
    )


@_verb("suspend", "Suspend cards", "Removes cards from review until unsuspended.")
def suspend(body: CardIds = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(suspend_cards(body.card_ids), start)


@_verb("unsuspend", "Unsuspend cards", "Returns suspended cards to their queue.")
def unsuspend(body: CardIds = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(unsuspend_cards(body.card_ids), start)


@_verb("bury", "Bury cards", "Hides cards until the next day.")
def bury(body: CardIds = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(bury_cards(body.card_ids), start)


@_verb("unbury", "Unbury cards", "Returns buried cards to their queue.")
def unbury(body: CardIds = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(unbury_cards(body.card_ids), start)


@_verb(
    "forget",
    "Reset cards to new",
    "Puts cards back in the new queue, optionally restoring their original position.",
)
def forget(body: ForgetRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    affected = forget_cards(
        body.card_ids,
        restore_position=body.restore_position,
        reset_counts=body.reset_counts,
    )
    return _result(affected, start)


@router.post(
    "/v1/cards:delete-empty",
    openapi_extra=requires("write:cards"),
    response_model=EmptyCardsResult,
    summary="Delete empty cards",
    description=(
        "Anki's Tools > Empty Cards: deletes the cards whose template shows nothing, in the "
        "whole collection, as one undo step. A note whose cards are all empty keeps its first "
        "card unless `keep_notes` is false, which deletes the note (and needs `write:notes`). "
        "With `dry_run`, answers what would be deleted and deletes nothing."
    ),
    tags=["Cards"],
    operation_id="cardsDeleteEmpty",
)
@handle_mutation_errors("delete-empty")
def delete_empty(body: Optional[EmptyCardsRequest] = Body(None)) -> dict:
    start = time.perf_counter()
    body = body or EmptyCardsRequest()  # no body: Anki's defaults
    if not body.keep_notes and not permitted("write:notes"):
        raise HTTPException(status_code=403, detail=current_denial("write:notes"))
    plan = (
        plan_empty_cards(body.keep_notes) if body.dry_run else delete_empty_cards(body.keep_notes)
    )
    plan = {k: v for k, v in plan.items() if k != "card_ids"}
    return {
        **plan,
        "dry_run": body.dry_run,
        "stats": {"duration_ms": round((time.perf_counter() - start) * 1000, 3)},
    }


@_verb(
    "set-due-date",
    "Set the due date",
    "`days` is '5' (due in five days) or '5-7' (a random day in that range).",
)
def set_due(body: SetDueDateRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(set_due_date(body.card_ids, body.days, body.config_key), start)


@_verb(
    "change-deck",
    "Move cards to another deck",
    "Takes deck_id or deck_name. The deck must already exist - this never creates one.",
)
def move(body: ChangeDeckRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(change_deck(body.card_ids, body.deck_id, body.deck_name), start)


@_verb(
    "reposition",
    "Reposition new cards",
    "Reassigns the position (`due`) of cards in the new queue.",
)
def reposition(body: RepositionRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    affected = reposition_cards(
        body.card_ids,
        starting_from=body.starting_from,
        step_size=body.step_size,
        randomize=body.randomize,
        shift_existing=body.shift_existing,
    )
    return _result(affected, start)


@_verb("set-flag", "Set the coloured flag", "0 clears the flag; 1-7 are Anki's colours.")
def flag(body: SetFlagRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    return _result(set_flag(body.card_ids, body.flag), start)


@_verb(
    "set-ease",
    "Set ease factors",
    "Per-card ease, stored as an integer 10x the percentage (250% is 2500).",
)
def ease(body: SetEaseRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    results: List[bool] = set_ease_factors(
        [{"id": e.id, "factor": e.ease_factor} for e in body.cards]
    )
    return _result(sum(1 for ok in results if ok), start)


@_verb(
    "set-memory-state",
    "Set FSRS memory state",
    "Overwrites per-card FSRS state (stability/difficulty, desired retention, "
    "decay) - how FSRS helper tools reschedule. An omitted field is left "
    "unchanged; an explicit null clears it. Needs the memory_state "
    "permission, which only the Everything role has by default.",
    permission="memory_state",
    because="Overwrites FSRS's own estimates",
)
def set_memory_state(body: SetMemoryStateRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    results: List[bool] = set_memory_states([e.dict(exclude_unset=True) for e in body.cards])
    return _result(sum(1 for ok in results if ok), start)


@_verb(
    "answer",
    "Answer cards",
    "Answers each card through the scheduler as if the button (`rating` 1-4: "
    "again/hard/good/easy) had been pressed in the reviewer. Works on a "
    "card in any state - answering a suspended card unsuspends it. A "
    "missing card is skipped; `affected` counts the cards answered.",
)
def answer(body: AnswerRequest = Body(...)) -> VerbResult:
    start = time.perf_counter()
    results: List[bool] = answer_cards(
        [{"card_id": e.card_id, "ease": e.rating} for e in body.answers]
    )
    return _result(sum(1 for ok in results if ok), start)


# The card columns Anki saves (Card._to_backend_card), each an integer. Not
# id (it names the card), mod and usn (Anki sets them), data (custom data has
# no raw form here): writing those answered 200 and changed nothing (6.75).
CARD_COLUMNS = frozenset(
    {
        "did",
        "due",
        "factor",
        "flags",
        "ivl",
        "lapses",
        "left",
        "nid",
        "odid",
        "odue",
        "ord",
        "queue",
        "reps",
        "type",
    }
)


@_verb(
    "set-values",
    "Set raw card columns",
    "Writes card columns as-is, with no validation beyond the column's "
    "type - the escape hatch AnkiConnect calls setSpecificValueOfCard. "
    "Columns: " + ", ".join(sorted(CARD_COLUMNS)) + "; each value an integer. "
    "Scheduling and linkage columns ("
    + ", ".join(sorted(CARD_COLUMNS & RISKY_CARD_COLUMNS))
    + ") corrupt the card when written badly, so they require `force: true`.",
)
def set_values(body: SetCardValuesRequest = Body(...)) -> VerbResult:
    for name, value in body.values.items():
        if name not in CARD_COLUMNS:
            raise ValidationError(f"can't write {name}; columns: {', '.join(sorted(CARD_COLUMNS))}")
        if type(value) is not int:
            raise ValidationError(f"{name} must be an integer")
    risky = sorted(set(body.values) & RISKY_CARD_COLUMNS)
    if risky and not body.force:
        raise ValidationError(f"columns {', '.join(risky)} need force=true to overwrite")
    start = time.perf_counter()
    try:
        set_card_values(body.card_id, body.values)
    except Exception as e:
        if type(e).__name__ == "NotFoundError":
            raise ResourceNotFoundError("card", body.card_id) from e
        raise
    return _result(1, start)


def _invalid(loc: tuple, msg: str) -> RequestValidationError:
    return RequestValidationError([{"loc": loc, "msg": msg, "type": "value_error"}])


@router.post(
    "/v1/cards:batch",
    openapi_extra=requires("write:cards"),
    response_model=BatchResult,
    summary="Run several scheduling verbs as one undoable operation",
    description=(
        "Runs the listed scheduling verbs in order as a single undo entry "
        '("Card Batch") - one Ctrl+Z in Anki reverts the whole batch, and '
        "the event stream sees one `op` carrying every card id involved. "
        'Each entry is `{"op": "<verb>", ...that verb\'s body}`, where '
        "`<verb>` is one of: " + ", ".join(sorted(BATCH_VERBS)) + ". "
        "Everything checkable is validated before any write; a backend error "
        "mid-run (rare) leaves the earlier steps applied with the undo "
        "history cleared - the batch is one undo entry, not a transaction. "
        "`answer`, `set-values` and `set-memory-state` are deliberately not "
        "batchable."
    ),
    tags=["Cards"],
    operation_id="cardsBatch",
)
@handle_mutation_errors("batch")
def batch(body: BatchRequest = Body(...)) -> BatchResult:
    start = time.perf_counter()
    # Each step is checked against its verb's body here, so a bad one is the
    # same 422 any body gets, located in `operations` (6.75).
    if not body.operations:
        raise _invalid(("body", "operations"), "at least one operation is required")
    parsed = []
    for i, item in enumerate(body.operations):
        name = item.get("op")
        if name not in BATCH_VERBS:
            raise _invalid(
                ("body", "operations", i, "op"),
                f"unknown op {name!r}; expected one of {', '.join(sorted(BATCH_VERBS))}",
            )
        model = BATCH_VERBS[name][0]
        try:
            parsed.append((name, model.parse_obj({k: v for k, v in item.items() if k != "op"})))
        except PydanticValidationError as e:
            raise RequestValidationError(
                [
                    {**err, "loc": ("body", "operations", i) + field_loc(model, err["loc"])}
                    for err in e.errors()
                ]
            ) from e
    result = batch_cards(parsed)
    return BatchResult(
        affected=result["affected"],
        results=result["results"],
        stats={"duration_ms": round((time.perf_counter() - start) * 1000, 3)},
    )
