import time
from typing import List, Optional, Union

from fastapi import Body, Header, Query
from fastapi.responses import JSONResponse

from ...adapters import idempotency
from ...adapters.anki.note_batches import create_notes, upsert_notes
from ...adapters.anki.notes import (
    NOTE_SQL,
    change_note_type,
    check_notes,
    delete_notes,
    find_note_ids,
    get_notes_by_first_fields,
    get_notes_by_ids,
    page_note_ids,
    patch_note,
    plan_note_type_change,
)
from ...adapters.anki.sorting import NOTE_SORTS, find_sorted, sort_names
from ...adapters.ops import collection_op_run_async
from ...shared.errors import ValidationError, handle_mutation_errors
from ...shared.helpers import parse_include
from ...shared.permissions import requires
from ...shared.planning import (
    IndexSpec,
    MutationCaps,
    OrderSpec,
    SearchSpec,
    SourceCaps,
)
from ...shared.route_factory import create_resource_routes, make_id_getter
from ...shared.schemas.creation import IDEMPOTENCY_HELP
from ...shared.schemas.media import sanitize_media_filename
from ...shared.schemas.notes import (
    AttachmentRef,
    NoteCheckResponse,
    NoteCreate,
    NoteCreateResponse,
    NoteFiles,
    NoteIds,
    NoteInfo,
    NotePatch,
    NoteTypeChange,
    NoteTypeChangeResult,
    NoteUpsert,
    NoteUpsertResponse,
)
from ...shared.schemas.wrappers import VerbResult
from .media import require_local_files, resolve_upload, upload_name


class _AttachmentFailed(Exception):
    def __init__(self, message: str, ref: AttachmentRef, name: Optional[str] = None):
        super().__init__(message)
        self.message, self.ref, self.name = message, ref, name


def _fetch_files(req: NoteFiles) -> list:
    """A note's files, fetched on the request thread: downloads stay outside
    the collection operation. The first that can't be fetched is named."""
    files, seen = [], {}
    for kind, attachment in req.attachments():
        position = seen[kind] = seen.get(kind, -1) + 1
        try:
            name, data = resolve_upload(attachment)
            sanitize_media_filename(name)  # a bad name fails before anything is stored
        except ValidationError as exc:
            raise _AttachmentFailed(
                str(exc),
                AttachmentRef(kind=kind, position=position, filename=attachment.filename),
                upload_name(attachment),
            ) from exc
        files.append((kind, name, data, list(attachment.fields)))
    return files


def fetch_note_files(req: NoteFiles) -> list:
    """One note's files, for a request about that note alone: a file path needs
    local_files (403), and a file that can't be fetched is a 400 naming it."""
    require_local_files(a for _kind, a in req.attachments())
    try:
        return _fetch_files(req)
    except _AttachmentFailed as failure:
        ref = failure.ref
        named = f" ({failure.name})" if failure.name else ""
        raise ValidationError(f"{ref.kind} {ref.position}{named}: {failure.message}") from failure


def _patch_note(note_id: int, updates: dict):
    """PATCH: fields, tags and files in one update, as one undo step (backlog 6.58)."""
    return patch_note(note_id, updates, fetch_note_files(NotePatch.parse_obj(updates)))


caps = SourceCaps(
    # No fetch_all on purpose: materializing every note must be unreachable.
    # A bare GET /v1/notes routes through the scan tier, which pages ids
    # keyset-style (page_ids below) and hydrates one page at a time.
    indices=[
        IndexSpec(
            path=("id",),
            fetch_values=get_notes_by_ids,
            coerce=lambda v: int(v) if isinstance(v, (int, str)) and str(v).isdigit() else None,
        ),
        # Anki's first-field checksum index: "notes for these words" without
        # reading every note.
        IndexSpec(
            path=("first_field",),
            fetch_values=get_notes_by_first_fields,
            coerce=lambda v: v if isinstance(v, str) else None,
        ),
    ],
    # No columns_fetchers: no backend route returns a cheaper subset of a note.
    # page_ids: bare and where-filtered listings walk the notes primary key
    # keyset-style instead of materializing every note id per page request.
    # A `search=` query still enumerates in full - Anki search has no keyset.
    search=SearchSpec(
        find_ids=find_note_ids,
        hydrate=get_notes_by_ids,
        page_ids=page_note_ids,
        id_field="id",
        reads=("cards", "decks", "note_types", "tags"),
    ),
    # where clauses on note columns, and first_field by checksum, go into the
    # id query, with or without a search (backlog 9.13).
    sql=NOTE_SQL,
    # order= uses Anki's Browser sorts, in notes mode (backlog 8.1).
    order=OrderSpec(
        names=lambda: sort_names(True),
        documented=NOTE_SORTS,
        ordered_ids=lambda query, name, desc: find_sorted(query, name, desc, True),
    ),
    mutations=MutationCaps(
        patch=_patch_note,
        patch_body=NotePatch,
        delete=lambda nid: delete_notes([nid]) > 0,
    ),
)

# Query: GET /v1/notes (?search=...), POST /v1/notes/query
# Mutations: POST /v1/notes, PATCH /v1/notes/{note_id}, DELETE /v1/notes/{note_id}
router = create_resource_routes(
    path="/v1/notes",
    caps=caps,
    row_model=NoteInfo,
    id_getter=make_id_getter("id"),
    resource_name="note",
    resource_plural="notes",
    permission_resource="notes",
    tag="Notes",
    description="Notes hold the content; cards are generated from them by a note type's templates. Use `search` for Anki query syntax.",
)


@router.post(
    "/v1/notes:check",
    openapi_extra=requires("read:notes"),
    response_model=NoteCheckResponse,
    summary="Check whether notes can be added",
    description=(
        "Takes one note or an array, as POST /v1/notes does, and reports for each whether "
        "it can be added, and why not (empty first field, "
        "duplicate, unknown note type/deck). Adds nothing. include=duplicate_ids also looks up "
        "the notes each duplicate matches (duplicate_note_ids; null without it)."
    ),
    tags=["Notes"],
    operation_id="checkNotes",
)
@handle_mutation_errors("check")
def check(
    body: Union[List[NoteCreate], NoteCreate] = Body(
        ..., description="One note or an array of notes"
    ),
    include: Optional[str] = Query(
        default=None, description=("duplicate_ids: also look up the notes each duplicate matches.")
    ),
) -> dict:
    start = time.perf_counter()
    parts = parse_include(include, ["duplicate_ids"])
    results = check_notes(
        body if isinstance(body, list) else [body], include_duplicate_ids="duplicate_ids" in parts
    )
    # Keep response validation in FastAPI instead of building these models twice.
    return {
        "results": results,
        "stats": {"duration_ms": round((time.perf_counter() - start) * 1000, 3)},
    }


@router.post(
    "/v1/notes:delete",
    openapi_extra=requires("write:notes"),
    response_model=VerbResult,
    summary="Delete notes",
    description=(
        "Deletes the notes and their cards, as one undo step. A missing note is "
        "skipped; `affected` counts the notes deleted. Same `resource:verb` form "
        "as the card verbs."
    ),
    tags=["Notes"],
    operation_id="notesDelete",
)
@handle_mutation_errors("delete")
def delete(body: NoteIds = Body(...)) -> VerbResult:
    start = time.perf_counter()
    # No ids, no write: Anki would still record an empty undo step.
    affected = delete_notes(body.note_ids) if body.note_ids else 0
    return VerbResult(
        affected=affected, stats={"duration_ms": round((time.perf_counter() - start) * 1000, 3)}
    )


@router.post(
    "/v1/notes:change-note-type",
    openapi_extra=requires("write:notes"),
    response_model=NoteTypeChangeResult,
    summary="Change notes' note type",
    description=(
        "Anki's Change Note Type, for notes all of one note type: each new field takes an old "
        "field's content, and each new card template an old template's cards with their "
        "reviews. `fields` and `templates` name the maps; Anki's defaults fill the rest. "
        "Cards no new template takes are deleted, and Anki adds the cards a new template "
        "makes. One undo step; like editing a note type's fields, it needs a full sync next. "
        "With `dry_run`, answers the maps, the fields whose content would be lost and the "
        "cards that would be removed, and changes nothing. A missing note is skipped; "
        "notes of two note types are a 409; a change that changes nothing writes nothing."
    ),
    tags=["Notes"],
    operation_id="notesChangeNoteType",
)
@handle_mutation_errors("change note type")
def change_type(body: NoteTypeChange = Body(...)) -> dict:
    start = time.perf_counter()
    plan = plan_note_type_change(body) if body.dry_run else change_note_type(body)
    return {
        **plan,
        "dry_run": body.dry_run,
        "stats": {"duration_ms": round((time.perf_counter() - start) * 1000, 3)},
    }


@router.post(
    "/v1/notes:upsert",
    openapi_extra=requires("write:notes"),
    response_model=NoteUpsertResponse,
    response_model_exclude_none=True,
    summary="Create notes, or update the notes they match",
    description=(
        "Accepts one note object or an array, like POST /v1/notes. Each note is matched "
        "against existing notes of its note type: by default with Anki's duplicate check (the "
        "first field, HTML ignored, honoring duplicateScope), or by `match.field`'s exact "
        "content. No match: the note is created (duplicate rules apply). One match: that note "
        "is updated by `on_match`, and its cards stay in their decks. Several matches: the item "
        "fails as `ambiguous` with the note ids. Fields the request does not send are never "
        "touched; a field without a rule is filled only if empty. Returns created, updated "
        "(with the fields that changed) and failed; successful writes form one undo step."
    ),
    tags=["Notes"],
    operation_id="upsertNotes",
)
@handle_mutation_errors("upsert notes")
def upsert(
    body: Union[List[NoteUpsert], NoteUpsert] = Body(
        ..., description="One note or an array of notes"
    ),
    include: Optional[str] = Query(default=None, description="cards: also return card IDs."),
) -> NoteUpsertResponse:
    return upsert_notes(
        body if isinstance(body, list) else [body],
        include_cards="cards" in parse_include(include, ["cards"]),
    )


def _fetch_attachments(candidates: List[NoteCreate]) -> dict:
    """Each note's files, fetched here on the request thread (downloads stay
    outside the collection operation); a note whose file can't be fetched
    fails alone."""
    attachments, errors = {}, {}
    for index, req in enumerate(candidates):
        try:
            files = _fetch_files(req)
        except _AttachmentFailed as failure:
            errors[index] = (failure.message, failure.ref)
            continue
        if files:
            attachments[index] = files
    return {"attachments": attachments, "attachment_errors": errors}


@router.post(
    "/v1/notes",
    openapi_extra=requires("write:notes"),
    response_model=NoteCreateResponse,
    response_model_exclude_none=True,
    summary="Create one or more notes",
    description=(
        "Accepts one note object or an array. Always returns created and failed arrays, "
        "with zero-based input indexes (0 for a single object). Valid notes stay saved "
        "when another note is rejected. Inputs are processed in order and successful additions "
        "form one undo step. Malformed request bodies return 422 before writes. "
        "include adds parts, comma-separated: cards for each note's card IDs, duplicate_ids for "
        "the existing notes each duplicate matches (as POST /v1/notes:check reports them). Files can come with each note in "
        "audio, video and picture, as in AnkiConnect: each is stored once its note passes its "
        "checks, and its reference is appended to the listed fields. For many or large files, "
        "or one file shared by several notes, upload them to /v1/media first instead."
    ),
    tags=["Notes"],
    operation_id="createNotes",
)
@handle_mutation_errors("create notes")
def create(
    body: Union[List[NoteCreate], NoteCreate] = Body(
        ..., description="One note or an array of notes"
    ),
    include: Optional[str] = Query(
        default=None,
        description=(
            "Extra parts, comma-separated: cards (each note's card IDs), duplicate_ids (the notes each "
            "duplicate matches)."
        ),
    ),
    idempotency_key: Optional[str] = Header(
        None, alias="Idempotency-Key", description=IDEMPOTENCY_HELP
    ),
) -> Union[NoteCreateResponse, JSONResponse]:
    candidates = body if isinstance(body, list) else [body]
    require_local_files(a for c in candidates for _kind, a in c.attachments())
    parts = parse_include(include, ["cards", "duplicate_ids"])
    include_cards, include_duplicate_ids = "cards" in parts, "duplicate_ids" in parts
    if not idempotency_key:
        return create_notes(
            candidates,
            include_cards=include_cards,
            include_duplicate_ids=include_duplicate_ids,
            **_fetch_attachments(candidates),
        )

    def start(done, fail):
        # Recorded when the write completes, even after this request's 503.
        collection_op_run_async(
            create_notes.__wrapped__,
            candidates,
            include_cards=include_cards,
            include_duplicate_ids=include_duplicate_ids,
            **_fetch_attachments(candidates),
            on_success=lambda r: done(r.dict(exclude_none=True)),
            on_failure=fail,
        )

    response, replayed = idempotency.run(
        idempotency.scope("POST /v1/notes", idempotency_key),
        idempotency.fingerprint(
            [c.dict() for c in candidates], include_cards, include_duplicate_ids
        ),
        start,
    )
    return JSONResponse(response, headers={"Idempotent-Replayed": "true"} if replayed else None)
