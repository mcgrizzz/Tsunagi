from typing import Any, Dict, List, Mapping, Optional, Sequence

from anki.collection import Collection
from anki.models import NotetypeId

from ...shared.errors import ResourceNotFoundError, ValidationError
from ...shared.helpers import (
    copy_if_present,
    ensure_name_free,
    find_in_subresource,
    normalize_field_names,
    validate_nonempty_list,
    validate_required_keys,
    validate_subresource_order,
)
from ...shared.schemas.models import (
    FieldCreate,
    FieldPatch,
    NoteTypeCreate,
    NoteTypeInfo,
    NoteTypePatch,
    TemplateCreate,
    TemplatePatch,
)
from ..event_results import card_changes
from ..ops import ValueWithChanges, as_collection_op, as_query_op


@as_query_op  # Read, off the UI thread
def list_models(col: Collection, wants=None) -> List[NoteTypeInfo]:
    return [
        NoteTypeInfo.parse_obj(m) for m in col.models.all()
    ]  # 1 query + 3*each notetype This is worst case since it runs on all notetypes


@as_query_op
def get_model_ids(col: Collection) -> List[int]:
    """List IDs through Anki's lightweight metadata API, without loading models."""
    return [int(nt.id) for nt in col.models.all_names_and_ids()]


@as_query_op
def get_models_by_ids(
    col: Collection, ids: Sequence[int], wants=None, *, include_counts=False
) -> List[Any]:
    if wants is not None and "note_count" in wants and wants <= {"id", "name", "note_count"}:
        by_id = {row["id"]: row for row in _model_counts(col)}
        return [by_id[mid] for mid in ids if mid in by_id]
    mm = col.models
    out: List[NoteTypeInfo] = []
    for mid in ids:
        m = mm.get(mid)
        if m:
            out.append(_model_info(mm, m, wants, include_counts))
    return out


@as_query_op
def get_models_by_names(
    col: Collection, names: Sequence[str], wants=None, *, include_counts=False
) -> List[Any]:
    if wants is not None and "note_count" in wants and wants <= {"id", "name", "note_count"}:
        by_name = {row["name"]: row for row in _model_counts(col)}
        return [by_name[name] for name in names if name in by_name]
    mm = col.models
    name_to_id = {nt.name: NotetypeId(nt.id) for nt in mm.all_names_and_ids()}

    out: List[NoteTypeInfo] = []
    for name in names:
        if name in name_to_id:
            m = mm.get(name_to_id[name])
            if m:
                out.append(_model_info(mm, m, wants, include_counts))
    return out


def _model_info(mm, model, wants, include_counts):
    info = NoteTypeInfo.parse_obj(model)
    if (wants is None and include_counts) or (wants is not None and "note_count" in wants):
        info.note_count = int(mm.use_count(model))
    return info


def _model_counts(col):
    return [
        {"id": int(nt.id), "name": nt.name, "note_count": int(nt.use_count)}
        for nt in col.models.all_use_counts()
    ]


@as_query_op
def get_model_names_and_counts(col: Collection, wants=None) -> List[Mapping[str, Any]]:
    """Anki owns the count query; no model definitions or note IDs are loaded."""
    return _model_counts(col)


@as_query_op
def get_raw_models(
    col: Collection, ids: Sequence[int] = (), names: Sequence[str] = ()
) -> Dict[Any, Dict[str, Any]]:
    """
    Raw schema11 notetype dicts, keyed by whichever lookup was used.

    The compat findModelsBy* actions must return Anki's dict verbatim;
    routing them through NoteTypeInfo would silently drop any schema11 key the
    schema doesn't model.
    """
    mm = col.models
    out: Dict[Any, Dict[str, Any]] = {}
    for mid in ids:
        m = mm.get(int(mid))
        if m:
            out[int(mid)] = m
    for name in names:
        m = mm.by_name(name)
        if m:
            out[name] = m
    return out


@as_query_op
def get_model_names_and_ids(col: Collection, wants=None) -> List[Mapping[str, Any]]:  # 1 query
    res: List[Mapping[str, Any]] = []
    for nt in col.models.all_names_and_ids():
        # nt.id is NotetypeId -> int() is fine
        res.append({"id": int(nt.id), "name": nt.name})
    return res


def _saved(mm, model_id: int, changes=None, event_changes=None) -> Any:
    """
    Re-read a notetype after saving it, carrying the save's OpChanges when
    the caller has one (so the op reports real changes, not a blank).

    Anki assigns field/template ordinals in the BACKEND on save - new_field()
    and new_template() hand back ord=None, and add_field()/add_template() only
    append. Serializing the in-memory working copy would emit a null ord (and,
    after a removal or reposition, stale ones). One extra read buys the truth.
    """
    info = NoteTypeInfo.parse_obj(mm.get(int(model_id)))
    return (
        ValueWithChanges(info, changes, event_changes=event_changes)
        if changes is not None
        else info
    )


# requires: name, flds (need a name), tmpls
# optional: field properties, template properties, type, css
@as_collection_op  # Undoable, background thread
def create_model(col: Collection, data: Dict[str, Any]) -> NoteTypeInfo:
    mm = col.models

    # Normalize field names (accepts both "fields"/"flds", "templates"/"tmpls", etc.)
    data = normalize_field_names(data, NoteTypeCreate)

    # Validate required fields
    validate_required_keys(data, ["name"])
    name = data["name"]
    flds = validate_nonempty_list(data, "flds", "field")
    tmpls = validate_nonempty_list(data, "tmpls", "template")

    ensure_name_free("Note type", name, [n.name for n in mm.all_names_and_ids()])

    # Create new model (defaults to standard type)
    m = mm.new(name)

    # Set to cloze type if explicitly requested
    if data.get("type") == 1:
        m["type"] = 1

    # Copy optional model-level properties
    copy_if_present(data, m, ["css"])

    # Add fields
    for fld_data in flds:
        # Normalize field data (accepts both "plain_text"/"plainText", etc.)
        fld_data = normalize_field_names(fld_data, FieldCreate)

        validate_required_keys(fld_data, ["name"])
        ensure_name_free("Field", fld_data["name"], [f["name"] for f in m["flds"]])
        fm = mm.new_field(fld_data["name"])

        # Copy optional field properties (using Anki's names after normalization)
        copy_if_present(
            fld_data,
            fm,
            [
                "sticky",
                "rtl",
                "font",
                "size",
                "description",
                "plainText",
                "collapsed",
                "excludeFromSearch",
                "preventDeletion",
            ],
        )

        mm.add_field(m, fm)

    # Add templates
    for idx, tmpl_data in enumerate(tmpls, start=1):
        # Normalize template data
        tmpl_data = normalize_field_names(tmpl_data, TemplateCreate)

        # Default to "Card #" if no name provided
        template_name = tmpl_data.get("name", f"Card {idx}")
        ensure_name_free("Template", template_name, [t["name"] for t in m["tmpls"]])
        t = mm.new_template(template_name)

        # Copy optional template properties
        copy_if_present(tmpl_data, t, ["qfmt", "afmt", "bqfmt", "bafmt"])

        mm.add_template(m, t)

    # Save the model to collection
    changes = mm.add(m)

    return _saved(mm, m["id"], changes)


@as_collection_op
def find_and_replace_in_models(
    col: Collection,
    find_text: str,
    replace_text: str,
    model_name: Optional[str] = None,
    front: bool = True,
    back: bool = True,
    css: bool = True,
    note_type_id: Optional[int] = None,
) -> int:
    """
    Literal (non-regex) replace across template sides and styling, in one
    note type (by id, else by name) or all of them.
    Returns how many models actually contained the text.
    """
    mm = col.models
    if note_type_id is not None or model_name:
        target = mm.get(int(note_type_id)) if note_type_id is not None else mm.by_name(model_name)
        if not target:
            raise ResourceNotFoundError(
                "Note type", note_type_id if note_type_id is not None else model_name
            )
        models = [target]
    else:
        models = mm.all()

    hits, fronts = [], []
    for m in models:
        hit = False
        if css and find_text in m.get("css", ""):
            hit = True
            m["css"] = m["css"].replace(find_text, replace_text)
        for tmpl in m.get("tmpls", []):
            if front and find_text in tmpl.get("qfmt", ""):
                hit = True
                fronts += [m["id"]] if m["id"] not in fronts else []
                tmpl["qfmt"] = tmpl["qfmt"].replace(find_text, replace_text)
            if back and find_text in tmpl.get("afmt", ""):
                hit = True
                tmpl["afmt"] = tmpl["afmt"].replace(find_text, replace_text)
        if hit:
            hits.append(m)
    cards = template_cards(col, *fronts) if fronts else None
    changes = None
    for m in hits:
        changes = mm.update_dict(m)
    return (
        ValueWithChanges(len(hits), changes, event_changes=cards)
        if changes is not None
        else len(hits)
    )


# ====================
# Top-Level Mutations
# ====================


@as_collection_op
def patch_model(col: Collection, model_id: int, updates: Dict[str, Any]) -> NoteTypeInfo:
    """
    Update top-level model properties (name, css, sort_field/sortf).

    PATCH /v1/note-types/{id}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    # Normalize field names (accepts both "sort_field"/"sortf", etc.)
    updates = normalize_field_names(updates, NoteTypePatch)
    if "name" in updates:
        ensure_name_free(
            "Note type",
            updates["name"],
            [n.name for n in mm.all_names_and_ids() if int(n.id) != int(model_id)],
        )

    # Apply updates to allowed top-level properties. Note: a notetype's "type"
    # (standard vs cloze) is fixed at creation and intentionally not patchable.
    copy_if_present(updates, m, ["name", "css", "sortf"])
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes)


@as_collection_op
def delete_model(col: Collection, model_id: int) -> bool:
    """
    Delete a model/notetype.

    DELETE /v1/note-types/{id}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    changes = mm.remove(model_id)
    return ValueWithChanges(True, changes)


# ====================
# Field Subresource Mutations
# ====================


@as_collection_op
def create_field(col: Collection, model_id: int, field_data: Dict[str, Any]) -> NoteTypeInfo:
    """
    Add a new field to a model.

    POST /v1/note-types/{id}/fields
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    # Normalize field names (accepts both "plain_text"/"plainText", etc.)
    field_data = normalize_field_names(field_data, FieldCreate)

    validate_required_keys(field_data, ["name"])
    ensure_name_free("Field", field_data["name"], [f["name"] for f in m["flds"]])
    field = mm.new_field(field_data["name"])

    # Apply optional field properties (using Anki's names after normalization)
    copy_if_present(
        field_data,
        field,
        [
            "font",
            "size",
            "sticky",
            "rtl",
            "description",
            "plainText",
            "collapsed",
            "excludeFromSearch",
            "preventDeletion",
        ],
    )

    mm.add_field(m, field)
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes)


@as_collection_op
def patch_field(
    col: Collection, model_id: int, field_name: str, updates: Dict[str, Any]
) -> NoteTypeInfo:
    """
    Update a field's properties.

    PATCH /v1/note-types/{id}/fields/{name}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    # Normalize field names (accepts both "plain_text"/"plainText", etc.)
    updates = normalize_field_names(updates, FieldPatch)

    field = find_in_subresource(m, "flds", field_name, "name")

    # Special handling for rename
    if "name" in updates:
        ensure_name_free("Field", updates["name"], [f["name"] for f in m["flds"] if f is not field])
        # This helper saves and refreshes rewritten template references before
        # the final save below; rename_field alone leaves the working dict stale.
        mm.renameField(m, field, updates["name"])

    # Direct property updates (using Anki's names after normalization)
    copy_if_present(
        updates,
        field,
        [
            "font",
            "size",
            "sticky",
            "rtl",
            "description",
            "plainText",
            "collapsed",
            "excludeFromSearch",
            "preventDeletion",
        ],
    )

    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes)


@as_collection_op
def delete_field(col: Collection, model_id: int, field_name: str) -> NoteTypeInfo:
    """
    Remove a field from a model.

    DELETE /v1/note-types/{id}/fields/{name}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    if len(m["flds"]) <= 1:
        raise ValidationError("Cannot delete last field. A note type must have at least one field.")

    field = find_in_subresource(m, "flds", field_name, "name")
    mm.remove_field(m, field)
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes)


@as_collection_op
def reorder_fields(col: Collection, model_id: int, order: List[str]) -> NoteTypeInfo:
    """
    Reorder fields in a model.

    PUT /v1/note-types/{id}/fields:order
    Body: {"order": ["field1", "field2", ...]}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    validate_subresource_order(m, "flds", order, "name")

    # Reposition each field to its new index
    for new_idx, field_name in enumerate(order):
        field = find_in_subresource(m, "flds", field_name, "name")
        mm.reposition_field(m, field, new_idx)

    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes)


# ====================
# Template Subresource Mutations
# ====================


def template_cards(col: Collection, *model_ids: int) -> Any:
    """Note types' cards, for the event of a save that adds, removes, reorders
    templates or changes a front: Anki deletes the removed templates' cards,
    renumbers moved ones' and generates any a front now makes (6.96, 6.134)."""
    mids = ",".join(str(int(mid)) for mid in model_ids)
    return card_changes(col, f"nid in (select id from notes where mid in ({mids}))")


@as_collection_op
def create_template(col: Collection, model_id: int, template_data: Dict[str, Any]) -> NoteTypeInfo:
    """
    Add a new template to a model.

    POST /v1/note-types/{id}/templates
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    # Normalize template data
    template_data = normalize_field_names(template_data, TemplateCreate)

    # Default name if not provided
    name = template_data.get("name", f"Card {len(m['tmpls']) + 1}")
    ensure_name_free("Template", name, [t["name"] for t in m["tmpls"]])
    template = mm.new_template(name)

    # Apply optional template properties
    copy_if_present(template_data, template, ["qfmt", "afmt", "bqfmt", "bafmt"])

    mm.add_template(m, template)
    cards = template_cards(col, model_id)
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes, cards)


@as_collection_op
def patch_template(
    col: Collection, model_id: int, template_name: str, updates: Dict[str, Any]
) -> NoteTypeInfo:
    """
    Update a template's properties.

    PATCH /v1/note-types/{id}/templates/{name}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    # Normalize template data
    updates = normalize_field_names(updates, TemplatePatch)

    template = find_in_subresource(m, "tmpls", template_name, "name")
    if "name" in updates:
        ensure_name_free(
            "Template", updates["name"], [t["name"] for t in m["tmpls"] if t is not template]
        )

    # Apply property updates
    copy_if_present(updates, template, ["name", "qfmt", "afmt", "bqfmt", "bafmt"])

    cards = template_cards(col, model_id) if "qfmt" in updates else None
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes, cards)


@as_collection_op
def delete_template(col: Collection, model_id: int, template_name: str) -> NoteTypeInfo:
    """
    Remove a template from a model.

    DELETE /v1/note-types/{id}/templates/{name}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    if len(m["tmpls"]) <= 1:
        raise ValidationError(
            "Cannot delete last template. A note type must have at least one template."
        )

    template = find_in_subresource(m, "tmpls", template_name, "name")
    cards = template_cards(col, model_id)
    mm.remove_template(m, template)
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes, cards)


@as_collection_op
def reorder_templates(col: Collection, model_id: int, order: List[str]) -> NoteTypeInfo:
    """
    Reorder templates in a model.

    PUT /v1/note-types/{id}/templates:order
    Body: {"order": ["template1", "template2", ...]}
    """
    mm = col.models
    m = mm.get(model_id)
    if not m:
        raise ResourceNotFoundError("Note type", model_id)

    validate_subresource_order(m, "tmpls", order, "name")

    # Reposition each template to its new index
    for new_idx, template_name in enumerate(order):
        template = find_in_subresource(m, "tmpls", template_name, "name")
        mm.reposition_template(m, template, new_idx)

    cards = template_cards(col, model_id)
    changes = mm.update_dict(m)
    return _saved(mm, model_id, changes, cards)
