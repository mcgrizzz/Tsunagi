"""
Note reads and mutations.

Reads run off the UI thread via QueryOp; writes go through CollectionOp so
they land in Anki's undo stack. Duplicate/empty detection lives here too
(fields_check_impl) because both the native /v1 check endpoint and the
AnkiConnect compat layer need exactly the same answer.
"""

import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from anki.collection import Collection
from anki.consts import MODEL_CLOZE
from anki.utils import ids2str

from ...shared.errors import (
    ConflictError,
    DuplicateNoteError,
    ResourceNotFoundError,
    ValidationError,
)
from ...shared.schemas.media import MediaStored
from ...shared.schemas.notes import (
    FIELD_TEXT,
    WHOLE_ROW,
    NoteCreate,
    NoteInfo,
    NotePatch,
    NoteTypeChange,
    is_field_text,
    text_filter,
)
from ...shared.sql_query import Column, ColumnSource
from ..event_results import card_changes, note_result
from ..ops import ValueWithChanges, as_collection_op, as_query_op
from .id_queries import select_ids, select_rows
from .media import write_media

# note.fields_check() states (anki.notes.NoteFieldsCheckResult)
NORMAL, EMPTY, DUPLICATE, MISSING_CLOZE, NOTETYPE_NOT_CLOZE, FIELD_NOT_CLOZE = 0, 1, 2, 3, 4, 5

_STATE_NAMES = {
    NORMAL: "normal",
    EMPTY: "empty",
    DUPLICATE: "duplicate",
    MISSING_CLOZE: "missing_cloze",
}
# Named in `reason` only, under state "unknown": a new state would break
# clients of this minor that check the value (6.85; states in 0.8, 6.133).
_UNKNOWN_REASONS = {
    NOTETYPE_NOT_CLOZE: "cloze_outside_cloze_note_type",
    FIELD_NOT_CLOZE: "cloze_outside_cloze_field",
}


def _fields_to_map(fields: Any) -> Dict[str, str]:
    """Accept {"Front": "犬"} or [{"name": "Front", "value": "犬"}]."""
    if isinstance(fields, Mapping):
        return {str(k): "" if v is None else str(v) for k, v in fields.items()}
    out: Dict[str, str] = {}
    for item in fields or []:
        name = item.name if hasattr(item, "name") else item.get("name")
        value = item.value if hasattr(item, "value") else item.get("value", "")
        if not name:
            raise ValidationError("each field entry requires a 'name'")
        if name in out:
            raise ValidationError(f"duplicate field '{name}' in request")
        out[str(name)] = "" if value is None else str(value)
    return out


def _note_info(
    col: Collection,
    note: Any,
    model_names: Dict[int, str],
    wants: Optional[Set[str]] = None,
    cards_by_nid: Optional[Dict[int, List[int]]] = None,
) -> NoteInfo:
    return NoteInfo(**_note_row(col, note, model_names, wants, cards_by_nid))


# Which fields of a row carry their text (text_wants).
TextFor = Callable[[Dict[str, Any]], bool]


def _note_row(
    col: Collection,
    note: Any,
    model_names: Dict[int, str],
    wants: Optional[Set[str]] = None,
    cards_by_nid: Optional[Dict[int, List[int]]] = None,
    text: Optional[TextFor] = None,
) -> Dict[str, Any]:
    """
    A note as NoteInfo's field names and types, without per-row validation:
    the values come from Anki's own note. tests/test_note_rows.py checks the
    rows against the schema on each CI runtime.
    """
    fields = []
    if wants is None or "fields" in wants:
        names = list(note.keys())
        fields = [
            {"name": n, "value": v, "index": i}
            for i, (n, v) in enumerate(zip(names, note.fields, strict=True))
        ]
        if text:
            for field in fields:
                if text(field):
                    field["text"] = field_text(col, field["value"])
    # A backend call per note unless the page prefetched the map, and only
    # when the caller asked for the field at all.
    cards = None
    if wants is None or "cards" in wants:
        if cards_by_nid is not None:
            cards = cards_by_nid.get(int(note.id), [])
        else:
            cards = [int(c) for c in col.card_ids_of_note(note.id)]
    return {
        "id": int(note.id),
        "guid": getattr(note, "guid", "") or "",
        "note_type_id": int(note.mid),
        "note_type_name": model_names.get(int(note.mid), ""),
        "modified": int(getattr(note, "mod", 0) or 0),
        "usn": int(getattr(note, "usn", 0) or 0),
        "tags": list(note.tags),
        "first_field": note.fields[0] if note.fields else "",
        "fields": fields,
        "cards": cards,
    }


# What Anki's conversion changes: tags, entities, [sound:]/[[type:]], line
# breaks and the ends' whitespace. A value with none of them is its own text.
_CONVERTED = re.compile(r"[<&\[\n\r]")


def field_text(col: Collection, value: str) -> str:
    """A field without HTML, as Anki's Browser shows it (media filenames kept)."""
    if not _CONVERTED.search(value) and value == value.strip():
        return value
    return col._backend.html_to_text_line(text=value, preserve_media_filenames=True)


def text_wants(wants: Optional[Set[str]]) -> Tuple[Optional[Set[str]], Optional[TextFor]]:
    """A query's wants without its text markers and WHOLE_ROW, and which
    fields carry their text: None for none."""
    markers = {w for w in wants or () if is_field_text(w)}
    if not markers:
        return wants, None
    rest = None if WHOLE_ROW in wants else wants - markers
    if FIELD_TEXT in markers:
        return rest, lambda field: True
    filters = [text_filter(m) for m in markers]
    return rest, lambda field: any(field.get(key) in values for key, values in filters)


def _model_names(col: Collection) -> Dict[int, str]:
    # One call for the whole page; note.note_type() would be a backend call
    # per note.
    return {int(nt.id): nt.name for nt in col.models.all_names_and_ids()}


def _resolve_notetype(col: Collection, req: NoteCreate) -> Dict[str, Any]:
    if req.note_type_id is not None:
        nt = col.models.get(int(req.note_type_id))
        if not nt:
            raise ValidationError(f"Unknown note type id {req.note_type_id}")
        return nt
    if req.note_type_name:
        nt = col.models.by_name(req.note_type_name)
        if not nt:
            raise ValidationError(f"Unknown note type '{req.note_type_name}'")
        return nt
    raise ValidationError("one of 'note_type_id' or 'note_type_name' is required")


def _resolve_deck_id(col: Collection, req: NoteCreate) -> int:
    if req.deck_id is not None:
        deck = col.decks.get(int(req.deck_id), default=False)
        if not deck:
            raise ValidationError(f"Unknown deck id {req.deck_id}")
        return int(deck["id"])
    if req.deck_name:
        deck = col.decks.by_name(req.deck_name)
        if not deck:
            raise ValidationError(f"Unknown deck '{req.deck_name}'")
        return int(deck["id"])
    raise ValidationError("one of 'deck_id' or 'deck_name' is required")


# A note's attachment, fetched on the request thread: (kind, filename, bytes, fields).
Attachment = Tuple[str, str, bytes, List[str]]
_MARKUP = {"audio": "[sound:{}]", "video": "[sound:{}]", "picture": '<img src="{}">'}


def _with_references(values: Dict[str, str], files: List[Attachment]) -> Dict[str, str]:
    """Field values with each file's reference appended to its fields, as AnkiConnect does."""
    out = dict(values)
    for kind, name, _data, fields in files:
        for field in fields:
            out[field] = out.get(field, "") + _MARKUP[kind].format(name)
    return out


def _store_attachments(col: Collection, note: Any, files: List[Attachment]) -> List[MediaStored]:
    """Store a checked note's files. `_with_references` appended their
    references, by requested name, to the end of the fields they list; those
    appended references, and only they, are rewritten to the stored names.
    Rewriting every match instead pointed two same-named files at one, and
    retargeted a reference the client wrote itself. Returns what was stored."""
    out = []
    appended: Dict[
        str, List[Tuple[str, str]]
    ] = {}  # field -> (requested, stored) markup, in append order
    for kind, name, data, fields in files:
        stored, renamed = write_media(col, name, data)
        for field in fields:
            appended.setdefault(field, []).append(
                (_MARKUP[kind].format(name), _MARKUP[kind].format(stored))
            )
        out.append(
            MediaStored(filename=stored, requested_filename=name, renamed=renamed, size=len(data))
        )
    for field, references in appended.items():
        requested = "".join(r for r, _ in references)
        value = note[field]
        if value.endswith(requested):
            note[field] = value[: len(value) - len(requested)] + "".join(s for _, s in references)
    return out


def _check_fields(note: Any, names: Any, notetype_name: str) -> None:
    known = set(note.keys())
    for name in names:
        if name not in known:
            raise ValidationError(
                f"Unknown field '{name}' for note type '{notetype_name}'. Available: {sorted(known)}"
            )


def _apply_fields(note: Any, values: Dict[str, str], notetype_name: str) -> None:
    _check_fields(note, values, notetype_name)
    for name, value in values.items():
        note[name] = value


def _duplicate_ids(col: Collection, note: Any) -> List[int]:
    """Note ids sharing this note's first field within its notetype."""
    from anki.collection import SearchNode

    first = note.fields[0] if note.fields else ""
    query = col.build_search_string(
        SearchNode(dupe=SearchNode.Dupe(notetype_id=note.mid, first_field=first))
    )
    return [int(i) for i in col.find_notes(query) if int(i) != int(note.id or 0)]


def _duplicate_state(
    col: Collection, note: Any, req: NoteCreate, deck_id: int
) -> Tuple[int, Optional[List[int]]]:
    """
    Anki's check, then the request's duplicate scope. Returns the state and,
    for a scoped check, the matching note ids (None: use _duplicate_ids).

    Collection scope for the same note type is Anki's own check. Deck scope or
    check_all_note_types matches the first field's checksum like AnkiConnect, so a
    client gets the notes AnkiConnect would report. Empty and cloze checks stay
    Anki's.
    """
    from anki.utils import field_checksum

    state = fields_check_impl(col, note)
    opts = req.duplicate_scope_options
    deck_scope = req.duplicate_scope == "deck"
    all_models = bool(opts and opts.check_all_note_types)
    if state not in (NORMAL, DUPLICATE) or not (deck_scope or all_models):
        return state, None

    dids: Optional[Set[int]] = None
    if deck_scope:
        did = deck_id
        if opts and opts.deck_name is not None:
            deck = col.decks.by_name(opts.deck_name)
            if deck is None:
                raise ValidationError(f"Unknown duplicate scope deck '{opts.deck_name}'")
            did = int(deck["id"])
        dids = {did}
        if opts and opts.check_children:
            dids.update(int(child_id) for _name, child_id in col.decks.children(did))

    query = "select id from notes where csum = ?"
    args: List[Any] = [field_checksum(note.fields[0] if note.fields else "")]
    if not all_models:
        query += " and mid = ?"
        args.append(note.mid)
    ids = [int(nid) for nid in col.db.list(query, *args)]
    if dids is not None:
        ids = [
            nid
            for nid in ids
            if any(
                int(did) in dids for did in col.db.list("select did from cards where nid = ?", nid)
            )
        ]
    return (DUPLICATE if ids else NORMAL), ids


def fields_check_impl(col: Collection, note: Any) -> int:
    """
    Anki's own duplicate/empty/cloze check. A plain function taking `col` so
    it can be called from inside a CollectionOp - wrapping it as a QueryOp
    and calling it there would nest ops and hang until the op timeout.
    """
    return int(note.fields_check())


# ====================
# Reads
# ====================


@as_query_op
def page_note_ids(col: Collection, after_id: Optional[int], limit: int) -> List[int]:
    """
    The next `limit` note ids after `after_id` (None = from the start),
    ascending. `notes.id` is the primary key (unchanged across every Anki
    schema migration), so this is a pure index walk - the keyset page for a
    bare GET /v1/notes.
    """
    if after_id is None:
        return [int(i) for i in col.db.list("select id from notes order by id limit ?", int(limit))]
    return [
        int(i)
        for i in col.db.list(
            "select id from notes where id > ? order by id limit ?", int(after_id), int(limit)
        )
    ]


@as_query_op
def find_note_ids(col: Collection, query: str) -> List[int]:
    """
    Anki search -> note ids. An empty query means the whole collection
    (Anki's parser maps it to WholeCollection).
    """
    try:
        return [int(i) for i in col.find_notes(query)]
    except Exception as e:
        # A malformed search is a client error; without this every typo'd
        # search string becomes a 500.
        if type(e).__name__ in ("SearchError", "InvalidInput"):
            raise ValueError(f"Invalid Anki search: {e}") from e
        raise


@as_query_op
def get_notes_by_ids(
    col: Collection, ids: Sequence[int], wants: Optional[Set[str]] = None
) -> List[Dict[str, Any]]:
    wants, text = text_wants(wants)
    model_names = _model_names(col) if wants is None or "note_type_name" in wants else {}
    ints = [int(i) for i in ids]
    # One query for the whole page's card ids instead of a backend call per
    # note (ids are ints we produced; `order by nid, ord` matches
    # card_ids_of_note's per-note ordering).
    cards_by_nid: Optional[Dict[int, List[int]]] = None
    if ints and (wants is None or "cards" in wants):
        cards_by_nid = {}
        in_list = ",".join(str(i) for i in ints)
        for cid, nid in col.db.all(
            f"select id, nid from cards where nid in ({in_list}) order by nid, ord"
        ):
            cards_by_nid.setdefault(int(nid), []).append(int(cid))
    out: List[Dict[str, Any]] = []
    for nid in ints:
        try:
            note = col.get_note(nid)
        except Exception as e:
            if type(e).__name__ == "NotFoundError":
                continue  # missing ids are skipped, like get_models_by_ids
            raise
        out.append(_note_row(col, note, model_names, wants, cards_by_nid, text))
    return out


def _first_field_checksums(values: List[Any]) -> Optional[Tuple[str, List[Any]]]:
    """first_field == or in: the notes whose first field has one of these
    checksums, Anki's duplicate index. A superset: the checksum ignores HTML,
    and the predicate still compares the exact value."""
    from anki.utils import field_checksum

    strings = [v for v in values if isinstance(v, str)]  # other values never match
    if not strings:
        return None
    sums = sorted({field_checksum(v) for v in strings})
    return "csum in (" + ",".join("?" for _ in sums) + ")", sums


# Note fields that are columns, for the shared SQL layer; `first_field` narrows by checksum.
NOTE_SQL = ColumnSource(
    "notes",
    {
        "id": Column("id", "int"),
        "guid": Column("guid", "text"),
        "note_type_id": Column("mid", "int"),
        "modified": Column("mod", "int"),
        "usn": Column("usn", "int"),
    },
    select_ids,
    {"first_field": _first_field_checksums},
    rows=select_rows,
)


@as_query_op
def get_notes_by_first_fields(
    col: Collection, values: Sequence[Any], wants: Optional[Set[str]] = None
) -> List[Dict[str, Any]]:
    """
    Notes whose first field may equal one of `values`, from Anki's first-field
    checksum index (the one its duplicate check uses) instead of reading every
    note. The checksum ignores HTML, so this can return extra notes; the
    route's `where` filter still compares the exact value.
    """
    from anki.utils import field_checksum

    sums = sorted({field_checksum(str(v)) for v in values})
    if not sums:
        return []
    # Checksums are ints we computed, so they can go straight into the query.
    ids = col.db.list(
        f"select id from notes where csum in ({','.join(map(str, sums))}) order by id"
    )
    return get_notes_by_ids.__wrapped__(col, ids, wants)


@as_query_op
def check_notes(
    col: Collection, candidates: List[NoteCreate], *, include_duplicate_ids: bool = True
) -> List[Dict[str, Any]]:
    """
    Can these notes be added? Builds scratch notes that are never added, so
    this is a read - no undo entry, no collection mutation.
    """
    # The HTTP response schema validates these records once at the boundary.
    results: List[Dict[str, Any]] = []
    # A bulk check usually repeats one model/deck pair; resolve each distinct
    # reference once instead of two backend lookups per candidate.
    nt_cache: Dict[Any, Dict[str, Any]] = {}
    deck_cache: Dict[Any, int] = {}
    for index, req in enumerate(candidates):
        try:
            nt_key = (req.note_type_id, req.note_type_name)
            nt = nt_cache.get(nt_key)
            if nt is None:
                nt = nt_cache[nt_key] = _resolve_notetype(col, req)
            deck_key = (req.deck_id, req.deck_name)
            if deck_key not in deck_cache:
                deck_cache[deck_key] = _resolve_deck_id(col, req)
            note = col.new_note(nt)
            _apply_fields(note, _fields_to_map(req.fields), nt["name"])
            note.tags = list(req.tags)

            state, scoped = _duplicate_state(col, note, req, deck_cache[deck_key])
            dupes = None
            if include_duplicate_ids:
                dupes = (
                    []
                    if state != DUPLICATE
                    else scoped
                    if scoped is not None
                    else _duplicate_ids(col, note)
                )
            can_add = state == NORMAL or (state == DUPLICATE and req.allow_duplicate)
            results.append(
                dict(
                    index=index,
                    can_add=can_add,
                    state=_STATE_NAMES.get(state, "unknown"),
                    reason=None
                    if can_add
                    else _STATE_NAMES.get(state) or _UNKNOWN_REASONS.get(state, "unknown"),
                    duplicate_note_ids=dupes,
                )
            )
        except ValidationError as ve:
            results.append(
                dict(
                    index=index,
                    can_add=False,
                    state="invalid",
                    reason=str(ve),
                    duplicate_note_ids=[] if include_duplicate_ids else None,
                )
            )
    return results


# ====================
# Mutations
# ====================


def _prepare_note(
    col: Collection,
    req: NoteCreate,
    nt: Dict[str, Any],
    deck_id: int,
    *,
    include_duplicate_ids: bool = True,
    field_values: Optional[Dict[str, str]] = None,
) -> Any:
    """Build and validate one native note against the current collection.
    field_values replaces req.fields (attachment references already added)."""
    note = col.new_note(nt)
    _apply_fields(
        note, _fields_to_map(req.fields) if field_values is None else field_values, nt["name"]
    )
    note.tags = list(req.tags)

    state, scoped = _duplicate_state(col, note, req, deck_id)
    if state == EMPTY:
        raise ValidationError("first field is empty")
    if state == MISSING_CLOZE:
        raise ValidationError("cloze model requires at least one {{c1::...}} in a field")
    # Anki's Add window refuses these too.
    if state == NOTETYPE_NOT_CLOZE:
        raise ValidationError("cloze numbers can only be used on a cloze note type")
    if state == FIELD_NOT_CLOZE:
        raise ValidationError(
            "cloze numbers can only be used in fields that use the 'cloze:' filter"
        )
    if state not in (NORMAL, DUPLICATE):
        raise ValidationError(f"Anki refused the note (check state {state})")
    if state == DUPLICATE and not req.allow_duplicate:
        ids = (
            []
            if not include_duplicate_ids
            else scoped
            if scoped is not None
            else _duplicate_ids(col, note)
        )
        raise DuplicateNoteError(ids)
    return note


@as_collection_op
def create_note(col: Collection, data: Dict[str, Any]) -> NoteInfo:
    req = NoteCreate.parse_obj(data)
    nt = _resolve_notetype(col, req)
    deck_id = _resolve_deck_id(col, req)
    note = _prepare_note(col, req, nt, deck_id)

    changes = col.add_note(note, deck_id)
    # The backend normalizes tags/fields and updates metadata without changing
    # this Python Note. Read the persisted result once for both HTTP and events.
    info = _note_info(col, col.get_note(note.id), {int(nt["id"]): nt["name"]})
    return ValueWithChanges(info, changes, event_changes=lambda: note_result(info, created=True))


def _change_notetype(col: Collection, note: Any, req: NotePatch) -> None:
    """
    Retype a note in place.

    Rebinding `mid` resizes the note to the new notetype's field count, which
    blanks every value - so `fields` is required alongside, or the change would
    silently empty the note. Refreshing the private `_fmap` is what makes
    name-based assignment work afterwards; it is how Anki's own Note builds it,
    and how AnkiConnect's updateNoteModel does the same job.
    """
    if req.fields is None:
        raise ValidationError(
            "changing a note's note type requires 'fields': the new note type's fields "
            "start empty, so omitting them would erase the note"
        )

    if req.note_type_id is not None:
        notetype = col.models.get(int(req.note_type_id))
        missing: Any = req.note_type_id
    else:
        notetype = col.models.by_name(str(req.note_type_name))
        missing = req.note_type_name
    if not notetype:
        raise ResourceNotFoundError("Note type", missing)

    note.mid = int(notetype["id"])
    note._fmap = col.models.field_map(notetype)
    note.fields = [""] * len(notetype["flds"])


@as_collection_op(event_details=lambda note_id, updates, files=(): {"note_ids": [int(note_id)]})
def patch_note(
    col: Collection, note_id: int, updates: Dict[str, Any], files: Sequence[Attachment] = ()
) -> NoteInfo:
    """files: the body's attachments, fetched on the request thread. Each
    file's reference, by its stored name, is appended to its fields after
    `fields` is applied, unless the field already has it."""
    req = NotePatch.parse_obj(updates)
    if req.tags is not None and (req.add_tags or req.remove_tags):
        raise ValidationError("'tags' cannot be combined with 'add_tags'/'remove_tags'")

    try:
        note = col.get_note(int(note_id))
    except Exception as e:
        if type(e).__name__ == "NotFoundError":
            raise ResourceNotFoundError("Note", note_id) from e
        raise

    retype = req.note_type_id is not None or req.note_type_name is not None
    # A new type's cards are added, and a field edit can make a card.
    cards = (
        card_changes(col, "nid = ?", note.id) if retype or req.fields is not None or files else None
    )
    if retype:
        _change_notetype(col, note, req)

    model_names = _model_names(col)
    if req.fields is not None:
        _apply_fields(note, _fields_to_map(req.fields), model_names.get(int(note.mid), ""))

    if req.tags is not None:
        note.tags = list(req.tags)
    if req.add_tags:
        note.tags = list(note.tags) + [t for t in req.add_tags if t not in note.tags]
    if req.remove_tags:
        drop = set(req.remove_tags)
        note.tags = [t for t in note.tags if t not in drop]

    if files:
        _check_fields(
            note,
            [name for *_file, fields in files for name in fields],
            model_names.get(int(note.mid), ""),
        )
        for kind, name, data, fields in files:
            stored, _renamed = write_media(col, name, data)
            reference = _MARKUP[kind].format(stored)
            for field in fields:
                # A field that has the reference keeps one: a retried PATCH
                # adds nothing (backlog 6.63), as upsert's append does.
                if reference not in note[field]:
                    note[field] += reference

    changes = col.update_note(note)
    info = _note_info(col, col.get_note(note.id), model_names)
    return ValueWithChanges(
        info, changes, event_changes=lambda: {**(cards() if cards else {}), **note_result(info)}
    )


@as_collection_op(event_details=lambda ids: {"note_ids": [int(i) for i in ids]})
def delete_notes(col: Collection, ids: Sequence[int]) -> int:
    """Batch by design: one undoable op. Compat's deleteNotes reuses this."""
    nids = [int(i) for i in ids]
    # The notes' cards go with them; read their IDs first so the event can
    # name them, as Anki-side deletions do (change_scan reads graves).
    cids = col.db.list("select id from cards where nid in " + ids2str(nids))
    res = col.remove_notes(nids)
    return ValueWithChanges(
        int(getattr(res, "count", 0) or 0),
        res,
        event_changes=lambda: {"notes": {"deleted": list(ids)}, "cards": {"deleted": cids}},
    )


def _mapped(
    names: Dict[str, Optional[str]], new: List[str], old: List[str], kind: str, into: Any
) -> None:
    """Set `into[new index]` to the old index each named new item takes (-1: none)."""
    for new_name, old_name in names.items():
        if new_name not in new:
            raise ValidationError(f"The new note type has no {kind} '{new_name}'")
        if old_name is not None and old_name not in old:
            raise ValidationError(f"The notes' note type has no {kind} '{old_name}'")
        into[new.index(new_name)] = -1 if old_name is None else old.index(old_name)


def _note_type_plan(col: Collection, body: NoteTypeChange) -> Tuple[Any, Dict[str, Any]]:
    """Anki's change request for the body (None: no notes), and what it does (6.118).
    Anki takes any note ids with any note type's maps, so the notes are checked here."""
    if body.note_type_id is not None:
        new = col.models.get(int(body.note_type_id))
        missing: Any = body.note_type_id
    else:
        new = col.models.by_name(str(body.note_type_name))
        missing = body.note_type_name
    if not new:
        raise ResourceNotFoundError("Note type", missing)
    nids = col.db.list("select id from notes where id in " + ids2str(body.note_ids))
    if not nids:
        return None, {
            "affected": 0,
            "fields": {},
            "templates": {},
            "lost_fields": [],
            "cards_removed": 0,
        }
    mids = col.db.list("select distinct mid from notes where id in " + ids2str(nids))
    if len(mids) > 1:
        names = _model_names(col)
        raise ConflictError(
            "The notes must all be of one note type; these are of "
            + ", ".join(sorted(names.get(int(m), str(m)) for m in mids))
        )
    old = col.models.get(int(mids[0]))
    info = col.models.change_notetype_info(
        old_notetype_id=int(old["id"]), new_notetype_id=int(new["id"])
    )
    req = info.input
    old_fields, new_fields = list(info.old_field_names), list(info.new_field_names)
    old_cloze, new_cloze = old["type"] == MODEL_CLOZE, new["type"] == MODEL_CLOZE
    if body.fields:
        _mapped(body.fields, new_fields, old_fields, "field", req.new_fields)
    if body.templates:
        if old_cloze or new_cloze:
            raise ValidationError(
                "templates can't be mapped to or from a cloze note type: "
                "cloze cards follow their cloze numbers"
            )
        _mapped(
            body.templates,
            list(info.new_template_names),
            list(info.old_template_names),
            "card template",
            req.new_templates,
        )
    req.note_ids.extend(nids)

    ords = col.db.list("select ord from cards where nid in " + ids2str(nids))
    if new_cloze:
        removed = 0  # cards keep their numbers
    elif old_cloze:
        removed = sum(1 for o in ords if o >= len(info.new_template_names))
    else:
        kept = {i for i in req.new_templates if i >= 0}
        removed = sum(1 for o in ords if o not in kept)
    taken = set(req.new_fields)
    return req, {
        "affected": len(nids),
        "fields": {
            name: (old_fields[i] if i >= 0 else None)
            for name, i in zip(new_fields, req.new_fields, strict=True)
        },
        "templates": None
        if old_cloze or new_cloze
        else {
            name: (info.old_template_names[i] if i >= 0 else None)
            for name, i in zip(info.new_template_names, req.new_templates, strict=True)
        },
        "lost_fields": [name for i, name in enumerate(old_fields) if i not in taken],
        "cards_removed": removed,
    }


def _unchanged(req: Any) -> bool:
    """The notes' own note type, every field and template where it was: Anki would
    still record a step and require a full sync."""
    return (
        req.old_notetype_id == req.new_notetype_id
        and list(req.new_fields) == list(range(len(req.new_fields)))
        and list(req.new_templates) == list(range(len(req.new_templates)))
    )


@as_query_op
def plan_note_type_change(col: Collection, body: NoteTypeChange) -> Dict[str, Any]:
    """What change_note_type would do, changing nothing (dry_run)."""
    return _note_type_plan(col, body)[1]


@as_collection_op(event_details=lambda body: {"note_ids": list(body.note_ids)})
def change_note_type(col: Collection, body: NoteTypeChange) -> Any:
    """Anki's Change Note Type: fields and cards mapped, reviews kept, one undo step."""
    req, plan = _note_type_plan(col, body)
    if req is None or _unchanged(req):
        return plan  # nothing to change, no write: Anki would still record a step
    nids = list(req.note_ids)
    before = set(col.db.list("select id from cards where nid in " + ids2str(nids)))
    changes = col.models.change_notetype_of_notes(req)
    after = set(col.db.list("select id from cards where nid in " + ids2str(nids)))
    return ValueWithChanges(
        plan,
        changes,
        event_changes=lambda: {
            "notes": {"updated": nids},
            "cards": {
                "created": sorted(after - before),
                "deleted": sorted(before - after),
                "updated": sorted(after & before),
            },
        },
    )


# ====================
# AnkiConnect-shaped entry points
#
# These exist so the compat layer is a translation over the same internals
# the native API uses, rather than a second path into Anki. They carry
# AnkiConnect's quirks (case-insensitive field names, scoped duplicate
# checks, media-before-dedup) which the native API deliberately does not.
# ====================


def _ac_options(options: Any) -> Dict[str, Any]:
    """
    Parse a note spec's `options`, reproducing canonical's strict bool checks
    (`1` is rejected, not coerced) and its exact messages.
    """
    from ...shared.compat_errors import (
        OPTION_ALLOW_DUPLICATE_BOOL,
        OPTION_CHECK_ALL_MODELS_BOOL,
        OPTION_CHECK_CHILDREN_BOOL,
    )

    try:
        out = {
            "allow_duplicate": False,
            "scope": None,
            "scope_deck": None,
            "check_children": False,
            "check_all_models": False,
        }
        if "allowDuplicate" in options:
            if not isinstance(options["allowDuplicate"], bool):
                raise ValueError(OPTION_ALLOW_DUPLICATE_BOOL)
            out["allow_duplicate"] = options["allowDuplicate"]
        if "duplicateScope" in options:
            out["scope"] = options["duplicateScope"]  # not type-validated by canonical
        dso = options["duplicateScopeOptions"] if "duplicateScopeOptions" in options else {}
        if "deckName" in dso:
            out["scope_deck"] = dso["deckName"]
        if "checkChildren" in dso:
            if not isinstance(dso["checkChildren"], bool):
                raise ValueError(OPTION_CHECK_CHILDREN_BOOL)
            out["check_children"] = dso["checkChildren"]
        if "checkAllModels" in dso:
            if not isinstance(dso["checkAllModels"], bool):
                raise ValueError(OPTION_CHECK_ALL_MODELS_BOOL)
            out["check_all_models"] = dso["checkAllModels"]
        return out
    except Exception as exc:
        raise ValueError(str(exc)) from exc


def _ac_apply_fields(note: Any, fields: Dict[str, str]) -> None:
    """Case-insensitive, first match wins, unknown names silently dropped."""
    lowered = {name.lower(): name for name in note.keys()}
    for name, value in fields.items():
        target = lowered.get(name.lower())
        if target is not None:
            note[target] = value


def _ac_duplicate_state(
    col: Collection, note: Any, deck: Dict[str, Any], opts: Dict[str, Any]
) -> int:
    """
    AnkiConnect's isNoteDuplicateOrEmptyInScope: 1 empty, 2 duplicate, 0 ok.

    The default branch delegates to Anki (matching canonical's use of
    dupeOrEmpty), so cloze/HTML handling comes along for free. The manual
    branch is a literal port with deliberately different semantics clients
    depend on: raw .strip() emptiness with no HTML stripping, and csum-only
    matching with no exact-text comparison.
    """
    from anki.utils import field_checksum

    if opts["scope"] != "deck" and not opts["check_all_models"]:
        return fields_check_impl(col, note) or NORMAL

    val = note.fields[0] if note.fields else ""
    if not val.strip():
        return EMPTY
    csum = field_checksum(val)

    dids = None
    if opts["scope"] == "deck":
        did = int(deck["id"])
        if opts["scope_deck"] is not None:
            other = col.decks.by_name(opts["scope_deck"])
            if other is None:
                return NORMAL  # invalid deck, so it cannot be a duplicate
            did = int(other["id"])
        dids = {did}
        if opts["check_children"]:
            for _name, child_id in col.decks.children(did):
                dids.add(int(child_id))

    query = "select id from notes where csum = ?"
    args: List[Any] = [csum]
    if note.id:
        query += " and id != ?"
        args.append(note.id)
    if not opts["check_all_models"]:
        query += " and mid = ?"
        args.append(note.mid)

    for nid in col.db.list(query, *args):
        if dids is None:
            return DUPLICATE
        for did2 in col.db.list("select did from cards where nid = ?", nid):
            if int(did2) in dids:
                return DUPLICATE
    return NORMAL


class _CheckLookups:
    """Successful lookups owned by one serialized validation operation."""

    def __init__(self):
        self.models = {}
        self.decks = {}

    @staticmethod
    def resolve(cache, lookup, name):
        # Preserve Anki's errors for invalid/unhashable names.
        if type(name) is not str:
            return lookup(name)
        if name not in cache:
            value = lookup(name)
            if value is not None:
                cache[name] = value
            return value
        return cache[name]


def _ac_prepare(col: Collection, spec, lookups=None):
    """Resolve and fill raw note input in AnkiConnect's validation order."""
    from ...shared.compat_errors import DECK_NOT_FOUND, MODEL_NOT_FOUND

    model_name = spec["modelName"]
    model = (
        col.models.by_name(model_name)
        if lookups is None
        else lookups.resolve(lookups.models, col.models.by_name, model_name)
    )
    if model is None:
        raise ValueError(MODEL_NOT_FOUND.format(model_name))
    deck_name = spec["deckName"]
    deck = (
        col.decks.by_name(deck_name)
        if lookups is None
        else lookups.resolve(lookups.decks, col.decks.by_name, deck_name)
    )
    if deck is None:
        raise ValueError(DECK_NOT_FOUND.format(deck_name))

    note = col.new_note(model)
    note.note_type()["did"] = deck["id"]
    note.tags = spec.get("tags", [])
    _ac_apply_fields(note, spec["fields"])
    return note, model, deck, spec.get("options", {})


@as_query_op
def ac_validate_note(col: Collection, spec, *, updating: bool = False) -> None:
    """Check the pre-media input before the request thread fetches attachments.

    The final operation prepares again: collection state can change while a
    download is in flight. No Anki note object crosses the operation boundary.
    """
    try:
        if updating:
            _ac_prepare_update(
                col, spec["id"], spec.get("fields"), fields_missing="fields" not in spec
            )
        else:
            _ac_prepare(col, spec)
    except Exception as exc:
        raise ValueError(str(exc)) from exc


def _ac_finish_check(
    col: Collection, note: Any, deck: Dict[str, Any], opts: Dict[str, Any]
) -> None:
    from ...shared.compat_errors import NOTE_DUPLICATE, NOTE_EMPTY

    state = _ac_duplicate_state(col, note, deck, opts)
    if state == EMPTY:
        raise ValueError(NOTE_EMPTY)
    if state == DUPLICATE and not opts["allow_duplicate"]:
        raise ValueError(NOTE_DUPLICATE)
    if state not in (NORMAL, EMPTY, DUPLICATE):
        raise ValueError("cannot create note for unknown reason")


def _ac_store_media(col: Collection, item: Mapping[str, Any]):
    """Return a plain storage outcome; field error handling remains below."""
    from os import fspath
    from os.path import basename

    try:
        if item.get("error") is not None:
            raise ValueError(item["error"])
        data = item.get("data")
        if data is None:
            return None  # skipHash matched
        if item.get("delete_existing") and not isinstance(item["filename"], str):
            # Upstream's deletion protobuf rejects the type before writeData.
            raise TypeError("bad argument type for built-in operation")
        # Preserve legacy filename type errors before invoking the backend.
        filename = fspath(item["filename"])
        if item.get("delete_existing"):
            col.media.trash_files([filename])
        # As AnkiConnect's storeMediaFile, through Anki's legacy writeData.
        stored = col.media.write_data(basename(filename), data)
        return {"filename": stored}
    except Exception as exc:
        return {"error": str(exc)}


def _ac_write_media(col: Collection, note: Any, media: Sequence[Dict[str, Any]]) -> None:
    """
    Store attachments and append their markup. Runs before the duplicate
    check (canonical order), so markup in the first field affects dedup.
    """
    for item in media:
        if "abort_error" in item:
            raise ValueError(item["abort_error"])
        try:
            outcome = (
                item["_storage_result"] if "_storage_result" in item else _ac_store_media(col, item)
            )
            if outcome is None:
                continue
            if "error" in outcome:
                raise ValueError(outcome["error"])
            stored = outcome["filename"]
            fields = item.get("fields")
            if type(fields) is list:
                for field in fields:
                    if field in note:
                        note[field] += item["markup"].format(stored)
        except Exception as error:
            message = str(error).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            try:
                # Upstream does not guard this path by type or key presence.
                # A missing/noniterable selection aborts the enclosing action.
                for field in item["fields"]:
                    if field in note:
                        note[field] += message
            except Exception as exc:
                raise ValueError(str(exc)) from exc


@as_collection_op
def ac_stage_note_media(
    col: Collection,
    spec,
    item: Dict[str, Any],
    field_values: Optional[Dict[str, Any]] = None,
    *,
    updating: bool = False,
):
    """Store one attachment and check continuation before the next download.

    Only plain field values and storage outcomes cross operation boundaries.
    The final note operation replays the outcomes against a freshly read note.
    """
    from anki.collection import OpChanges

    try:
        if updating:
            note = _ac_prepare_update(
                col, spec["id"], spec.get("fields"), fields_missing="fields" not in spec
            )
        else:
            note, _model, _deck, _options = _ac_prepare(col, spec)
        if field_values is not None:
            for name, value in field_values.items():
                if name in note:
                    note[name] = value
        staged = dict(item)
        if "abort_error" not in staged:
            staged["_storage_result"] = _ac_store_media(col, staged)
            staged.pop("data", None)  # release downloaded bytes after storage
        _ac_write_media(col, note, [staged])
        return ValueWithChanges((staged, dict(note.items())), OpChanges())
    except Exception as exc:
        raise ValueError(str(exc)) from exc


@as_collection_op
def ac_add_note(col: Collection, spec, media: Sequence[Dict[str, Any]] = ()) -> int:
    try:
        from ...shared.compat_errors import EMPTY_QUESTION

        note, _model, deck, raw_options = _ac_prepare(col, spec)
        _ac_write_media(col, note, media)
        _ac_finish_check(col, note, deck, _ac_options(raw_options))

        res = col.add_note(note, int(deck["id"]))
        if int(getattr(res, "count", 1) or 0) < 1:
            raise ValueError(EMPTY_QUESTION)
        return ValueWithChanges(
            int(note.id),
            res,
            event_changes=lambda: {
                "notes": {"created": [int(note.id)]},
                "cards": {"created": col.card_ids_of_note(note.id)},
            },
        )
    except Exception as exc:
        raise ValueError(str(exc)) from exc


@as_collection_op
def ac_check_note(col: Collection, spec, media: Sequence[Dict[str, Any]] = ()) -> bool:
    """Prepare a probe, including upstream media side effects, without adding it."""
    from anki.collection import OpChanges

    return ValueWithChanges(_ac_check(col, spec, media), OpChanges())


def _ac_check(col, spec, media=(), lookups=None):
    try:
        note, _model, deck, raw_options = _ac_prepare(col, spec, lookups)
        _ac_write_media(col, note, media)
        _ac_finish_check(col, note, deck, _ac_options(raw_options))
        return True
    except Exception as exc:
        raise ValueError(str(exc)) from exc


@as_collection_op
def ac_check_notes(col: Collection, specs):
    """Check a bounded, attachment-free batch using fresh Notes and shared setup."""
    from anki.collection import OpChanges

    lookups = _CheckLookups()
    results = []
    for spec in specs:
        try:
            _ac_check(col, spec, lookups=lookups)
            results.append((True, None))
        except Exception as exc:
            results.append((False, str(exc)))
    return ValueWithChanges(results, OpChanges())


def _ac_prepare_update(col: Collection, note_id: Any, fields: Any, *, fields_missing=False):
    """Apply fields to an unsaved note, shared by preflight and the final write."""
    from ...shared.compat_errors import NOTE_NOT_FOUND

    try:
        note = col.get_note(note_id)
        if fields_missing:
            raise KeyError("fields")
        # Exact-case here, unlike createNote and updateNoteModel.
        for name, value in fields.items():
            if name in note:
                note[name] = value
        return note
    except Exception as exc:
        if type(exc).__name__ == "NotFoundError":
            raise ValueError(NOTE_NOT_FOUND.format(note_id)) from exc
        raise ValueError(str(exc)) from exc


@as_collection_op
def ac_update_note_fields(
    col: Collection,
    note_id: Any,
    fields: Any,
    media: Sequence[Dict[str, Any]],
    *,
    fields_missing=False,
) -> None:
    from ...shared.compat_errors import NOTE_NOT_FOUND

    try:
        note = _ac_prepare_update(col, note_id, fields, fields_missing=fields_missing)
        _ac_write_media(col, note, media)
        cards = card_changes(col, "nid = ?", note.id)  # a field edit can make a card
        # An undo entry, unlike upstream: a write without one wipes Anki's undo history.
        return ValueWithChanges(
            None,
            col.update_note(note),
            event_changes=lambda: {**cards(), "notes": {"updated": [int(note.id)]}},
        )
    except Exception as exc:
        if type(exc).__name__ == "NotFoundError":
            raise ValueError(NOTE_NOT_FOUND.format(note_id)) from exc
        raise ValueError(str(exc)) from exc


@as_query_op
def notes_mod_times(col: Collection, note_ids: Sequence[int]) -> List[Dict[str, Any]]:
    # One indexed read for the whole batch - the old loop deserialized every
    # note's full field blob to report a single integer per id.
    ints = [int(n) for n in note_ids]
    mods: Dict[int, int] = {}
    if ints:
        for nid, mod in col.db.all(
            "select id, mod from notes where id in (" + ",".join(str(i) for i in ints) + ")"
        ):
            mods[int(nid)] = int(mod or 0)
    return [{"noteId": n, "mod": mods.get(n)} for n in ints]


def profile_name() -> str:
    """Current profile name (notesInfo reports it)."""
    try:
        from aqt import mw

        return mw.pm.name
    except Exception:
        return ""
