"""
AnkiConnect's rules (git.sr.ht/~foosoft/anki-connect):
- createNote assigns fields CASE-INSENSITIVELY, unknown names dropped.
- Media is attached BEFORE the duplicate check, so markup in the first field
  changes the dedup outcome.
- canAddNotesWithErrorDetail returns {"canAdd": true} with NO error key, and
  must always return exactly len(notes) entries without raising - Yomitan's
  "already added" badge substring-matches the duplicate error string.
"""

import base64
import hashlib
from os import fspath
from os.path import basename
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel

from ....adapters.anki.compat import raw_id_list
from ....adapters.anki.compat_only import (
    remove_unused_note_types,
    replace_tag_everywhere,
    replace_tag_on_notes,
)
from ....adapters.anki.notes import (
    ac_add_note,
    ac_check_note,
    ac_check_notes,
    ac_stage_note_media,
    ac_update_note_fields,
    ac_validate_note,
    delete_notes,
    get_notes_by_ids,
    notes_mod_times,
    profile_name,
)
from ....adapters.anki.tags import (
    add_tags,
    all_tags,
    clear_unused_tags,
    delete_tags,
    remove_tags,
)
from ....shared.compat_errors import (
    NOTE_UPDATE_NO_INPUT,
    NOTES_INFO_NO_INPUT,
    TAGS_MUST_BE_LIST,
)
from ....shared.compat_options import on_or_off
from ..registry import registry


class AddNoteParams(BaseModel):
    note: Any = ...


class AddNotesParams(BaseModel):
    notes: Any = ...


class UpdateNoteFieldsParams(BaseModel):
    note: Any = ...


class NotesInfoParams(BaseModel):
    notes: Any = None
    query: Optional[str] = None


class NotesLookupParams(BaseModel):
    notes: Any = ...


class FindNotesParams(BaseModel):
    query: Any = None


class DeleteNotesParams(BaseModel):
    notes: List[int]


_MARKUP = {"picture": '<img src="{}">', "audio": "[sound:{}]", "video": "[sound:{}]"}


def _as_list(value) -> List[Any]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    return [m for m in items if m is not None]


def _attachment_data(media: Dict[str, Any]) -> Optional[bytes]:
    from ....adapters.downloads import download_media
    from ....shared.permissions import current_denial, permitted

    encoded, path, url = media.get("data"), media.get("path"), media.get("url")
    if encoded:
        data = base64.b64decode(encoded)
    elif path:
        if not permitted("local_files"):
            raise ValueError("local 'path' uploads are disabled; " + current_denial("local_files"))
        with open(path, "rb") as fh:
            data = fh.read()
    elif url:
        data = download_media(url)
    else:
        raise ValueError('You must provide a "data", "path", or "url" field.')
    skip_hash = media.get("skipHash")
    if skip_hash is not None and skip_hash == hashlib.md5(data).hexdigest():
        return None
    return data


def _resolve_media(
    spec,
    *,
    fetch: bool = True,
    on_resolved: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for kind in ("audio", "video", "picture"):
        for media in _as_list(spec.get(kind) if isinstance(spec, dict) else None):
            entry: Dict[str, Any] = {
                "kind": kind,
                "markup": _MARKUP[kind],
                "data": None,
                "error": None,
            }
            if not isinstance(media, dict):
                try:
                    media["fields"]
                except Exception as exc:
                    entry["abort_error"] = str(exc)
                out.append(on_resolved(entry) if on_resolved else entry)
                if "abort_error" in entry:
                    return out
                continue
            if "fields" in media:
                entry["fields"] = media["fields"]
            # Unlike standalone storage, the nested default is falsy.
            entry["delete_existing"] = on_or_off(media.get("deleteExisting"), "deleteExisting")
            try:
                entry["filename"] = media["filename"]
                if fetch:
                    entry["data"] = _attachment_data(media)
                else:
                    entry["_storage_result"] = {"filename": basename(fspath(entry["filename"]))}
            except Exception as exc:
                entry["error"] = str(exc)
            out.append(on_resolved(entry) if on_resolved else entry)
            if entry["error"] is not None:
                try:
                    iter(entry["fields"])
                except (KeyError, TypeError):
                    return out
    return out


def _resolve_note_media(spec, *, updating: bool = False) -> List[Dict[str, Any]]:
    if isinstance(spec, dict) and any(spec.get(kind) for kind in _MARKUP):
        ac_validate_note(spec, updating=updating)
    field_values = None

    def stage(item):
        nonlocal field_values
        staged, field_values = ac_stage_note_media(spec, item, field_values, updating=updating)
        return staged

    return _resolve_media(spec, on_resolved=stage)


@registry.register("addNote", params=AddNoteParams, permission="write:notes")
def ac_addNote(p: AddNoteParams) -> int:
    spec = p.note
    return ac_add_note(spec, _resolve_note_media(spec))


@registry.register("addNotes", params=AddNotesParams, permission="write:notes")
def ac_addNotes(p: AddNotesParams) -> List[int]:
    created: List[int] = []
    errors: List[str] = []
    known = set(all_tags())
    for spec in _iter_notes(p.notes):
        try:
            created.append(ac_add_note(spec, _resolve_note_media(spec)))
        except Exception as e:
            errors.append(str(e))
    if errors:
        # All-or-nothing: canonical rolls back everything it created, and since
        # its rewrite the tags those notes put in the tag list too. A tag new to
        # the list has no older children, so removing it removes only those.
        if created:
            delete_notes(created)
            added = set(all_tags()) - known
            if added:
                delete_tags(" ".join(sorted(added)))
        raise ValueError(str(errors))
    return created


@registry.register("canAddNotes", params=AddNotesParams, permission="read:notes")
def ac_canAddNotes(p: AddNotesParams) -> List[bool]:
    return [ok for ok, _err in _can_add_many(p.notes)]


@registry.register("canAddNotesWithErrorDetail", params=AddNotesParams, permission="read:notes")
def ac_canAddNotesWithErrorDetail(p: AddNotesParams) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for ok, err in _can_add_many(p.notes):
        out.append({"canAdd": True} if ok else {"canAdd": False, "error": err})
    return out


def _iter_notes(notes):
    try:
        return iter(notes)
    except Exception as exc:
        raise ValueError(str(exc)) from exc


def _can_add(spec):
    try:
        ac_check_note(spec, _resolve_media(spec, fetch=False))
        return True, None
    except Exception as e:
        return False, str(e)


_CHECK_BATCH_SIZE = 64


def _can_add_many(notes):
    if not (
        type(notes) is list
        and all(type(spec) is dict and not any(kind in spec for kind in _MARKUP) for spec in notes)
    ):
        for spec in _iter_notes(notes):
            yield _can_add(spec)
        return
    for offset in range(0, len(notes), _CHECK_BATCH_SIZE):
        chunk = notes[offset : offset + _CHECK_BATCH_SIZE]
        try:
            results = ac_check_notes(chunk)
        except Exception as exc:
            results = [(False, str(exc))] * len(chunk)
        yield from results


@registry.register("updateNoteFields", params=UpdateNoteFieldsParams, permission="write:notes")
def ac_updateNoteFields(p: UpdateNoteFieldsParams) -> None:
    spec = p.note
    try:
        note_id = spec["id"]
    except Exception as exc:
        raise ValueError(str(exc)) from exc
    ac_update_note_fields(
        note_id,
        spec.get("fields"),
        _resolve_note_media(spec, updating=True),
        fields_missing="fields" not in spec,
    )
    return None


@registry.register("notesInfo", params=NotesInfoParams, permission="read:notes")
def ac_notesInfo(p: NotesInfoParams) -> List[Dict[str, Any]]:
    from collections import Counter

    from ....adapters.anki.compat import find_ids

    if p.notes is None and p.query is None:
        raise ValueError(NOTES_INFO_NO_INPUT)
    ids = find_ids(p.query) if p.query is not None else raw_id_list(p.notes)
    if any(type(nid) is not int for nid in ids):
        from ....adapters.anki.compat import validate_object_ids

        ids = validate_object_ids(ids, notes=True, note_cards=True)
    card_repetitions = Counter(
        nid for offset in range(0, len(ids), 999) for nid in set(ids[offset : offset + 999])
    )

    found = {}
    for i in range(0, len(ids), 250):
        for n in get_notes_by_ids(ids[i : i + 250]):
            found[n["id"]] = n
    profile = profile_name()
    out: List[Dict[str, Any]] = []
    for nid in ids:
        info = found.get(int(nid))
        if info is None:
            out.append({})  # missing note is {} - Yomitan relies on this
            continue
        out.append(
            {
                "noteId": info["id"],
                "profile": profile,
                "tags": info["tags"],
                "fields": {
                    f["name"]: {"value": f["value"], "order": f["index"]} for f in info["fields"]
                },
                "modelName": info["note_type_name"],
                "mod": info["modified"],
                "cards": (info["cards"] or []) * card_repetitions[nid],
            }
        )
    return out


@registry.register("findNotes", params=FindNotesParams, permission="read:notes")
def ac_findNotes(p: FindNotesParams) -> List[int]:
    from ....adapters.anki.compat import find_ids

    if p.query is None:
        return []
    return find_ids(p.query)


@registry.register("findCards", params=FindNotesParams, permission="read:cards")
def ac_findCards(p: FindNotesParams) -> List[int]:
    from ....adapters.anki.compat import find_ids

    if p.query is None:
        return []
    return find_ids(p.query, cards=True)


@registry.register("deleteNotes", params=DeleteNotesParams, permission="write:notes")
def ac_deleteNotes(p: DeleteNotesParams) -> None:
    delete_notes(p.notes)
    return None


class TagsParams(BaseModel):
    notes: Any = ...
    tags: Any = ...  # normally a space-separated string


class AddTagsParams(TagsParams):
    add: Any = True


@registry.register("addTags", params=AddTagsParams, permission="write:tags")
def ac_addTags(p: AddTagsParams) -> None:
    from ....adapters.anki.compat import bulk_note_tags

    bulk_note_tags(p.notes, p.tags, on_or_off(p.add, "add", null=True))
    return None


@registry.register("removeTags", params=TagsParams, permission="write:tags")
def ac_removeTags(p: TagsParams) -> None:
    from ....adapters.anki.compat import bulk_note_tags

    bulk_note_tags(p.notes, p.tags, False)
    return None


@registry.register("getTags", permission="read:tags")
def ac_getTags(_params: Dict[str, Any]) -> List[str]:
    return all_tags()


@registry.register("notesModTime", params=NotesLookupParams, permission="read:notes")
def ac_notesModTime(p: NotesLookupParams) -> List[Dict[str, Any]]:
    from ....adapters.anki.compat import validate_object_ids

    ids = raw_id_list(p.notes)
    if any(type(nid) is not int for nid in ids):
        ids = validate_object_ids(ids, notes=True)
    return [item if item["mod"] is not None else {} for item in notes_mod_times(ids)]


class UpdateNoteParams(BaseModel):
    note: Any = ...


class UpdateNoteModelParams(BaseModel):
    note: Any = ...


class NoteIdParams(BaseModel):
    note: Any = ...


class UpdateNoteTagsParams(BaseModel):
    note: Any = ...
    tags: Any


class ReplaceTagsParams(BaseModel):
    notes: Any = ...
    tag_to_replace: Any = ...
    replace_with_tag: Any = ...


class ReplaceTagsAllParams(BaseModel):
    tag_to_replace: Any = ...
    replace_with_tag: Any = ...


@registry.register("canAddNote", params=AddNoteParams, permission="read:notes")
def ac_canAddNote(p: AddNoteParams) -> bool:
    can_add, _ = _can_add(p.note)
    return can_add


@registry.register("canAddNoteWithErrorDetail", params=AddNoteParams, permission="read:notes")
def ac_canAddNoteWithErrorDetail(p: AddNoteParams) -> Dict[str, Any]:
    can_add, error = _can_add(p.note)
    return {"canAdd": True} if can_add else {"canAdd": False, "error": error}


@registry.register("updateNote", params=UpdateNoteParams, permission="write:notes")
def ac_updateNote(p: UpdateNoteParams) -> None:
    spec = p.note
    try:
        updated = False
        if "fields" in spec.keys():
            ac_update_note_fields(
                spec["id"], spec["fields"], _resolve_note_media(spec, updating=True)
            )
            updated = True
        if "tags" in spec.keys():
            _set_note_tags(spec["id"], spec["tags"])
            updated = True
        if not updated:
            raise ValueError(NOTE_UPDATE_NO_INPUT)
    except Exception as exc:
        raise ValueError(str(exc)) from exc


@registry.register("updateNoteModel", params=UpdateNoteModelParams, permission="write:notes")
def ac_updateNoteModel(p: UpdateNoteModelParams) -> None:
    from ....adapters.anki.compat import update_note_model_raw

    update_note_model_raw(p.note)


def _set_note_tags(note_id: int, tags: Any) -> None:
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError(TAGS_MUST_BE_LIST)
    from ....adapters.anki.compat import note_tags

    for old_tag in note_tags(note_id):
        remove_tags([note_id], old_tag)
    for new_tag in tags:
        add_tags([note_id], new_tag)


@registry.register("updateNoteTags", params=UpdateNoteTagsParams, permission="write:tags")
def ac_updateNoteTags(p: UpdateNoteTagsParams) -> None:
    _set_note_tags(p.note, p.tags)


@registry.register("getNoteTags", params=NoteIdParams, permission="read:tags")
def ac_getNoteTags(p: NoteIdParams) -> List[str]:
    from ....adapters.anki.compat import note_tags

    return note_tags(p.note)


@registry.register("clearUnusedTags", permission="write:tags")
def ac_clearUnusedTags(_params: Dict[str, Any]) -> None:
    clear_unused_tags()


@registry.register("replaceTags", params=ReplaceTagsParams, permission="write:tags")
def ac_replaceTags(p: ReplaceTagsParams) -> None:
    _, error = replace_tag_on_notes(p.notes, p.tag_to_replace, p.replace_with_tag)
    if error is not None:
        raise ValueError(error)


@registry.register("replaceTagsInAllNotes", params=ReplaceTagsAllParams, permission="write:tags")
def ac_replaceTagsInAllNotes(p: ReplaceTagsAllParams) -> None:
    _, error = replace_tag_everywhere(p.tag_to_replace, p.replace_with_tag)
    if error is not None:
        raise ValueError(error)


@registry.register("removeEmptyNotes", permission="write:notes")
def ac_removeEmptyNotes(_params: Dict[str, Any]) -> None:
    remove_unused_note_types()
