import copy
from typing import Any, Dict, List, Optional, Sequence

from anki.collection import Collection

from ...shared.errors import ResourceNotFoundError, ValidationError
from ...shared.helpers import ensure_name_free
from ..ops import as_collection_op, as_query_op

# Anki's built-in options group. Every deck falls back to it, so it can't go.
DEFAULT_CONFIG_ID = 1


def _config(col: Collection, config_id: int) -> Optional[Dict[str, Any]]:
    """
    DeckManager.get_config() cannot be trusted to report absence: it catches NotFoundError and
    returns None, but the backend's get_deck_config_legacy() doesn't raise - it falls back to the
    DEFAULT config.
    """
    conf = col.decks.get_config(int(config_id))
    if conf is None or int(conf.get("id", 0)) != int(config_id):
        return None
    return conf


def _merge(base: Dict[str, Any], updates: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@as_query_op
def list_deck_configs(col: Collection, wants=None) -> List[Dict[str, Any]]:
    return list(col.decks.all_config())


@as_query_op
def get_deck_configs_by_ids(
    col: Collection, ids: Sequence[int], wants=None
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for cid in ids:
        conf = _config(col, int(cid))
        if conf:
            out.append(conf)
    return out


@as_query_op
def get_deck_config_for_deck(col: Collection, deck_id: int) -> Dict[str, Any]:
    if col.decks.get(int(deck_id), default=False) is None:
        raise ResourceNotFoundError("deck", int(deck_id))
    return col.decks.config_dict_for_deck_id(int(deck_id))


@as_collection_op
def create_deck_config(col: Collection, data: Dict[str, Any]) -> Dict[str, Any]:
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValidationError("'name' is required")
    ensure_name_free("Preset", name, [c["name"] for c in col.decks.all_config()])

    clone_from = data.get("clone_from_id", data.get("cloneFromId"))
    source: Optional[Dict[str, Any]] = None
    if clone_from is not None:
        source = _config(col, int(clone_from))
        if source is None:
            raise ResourceNotFoundError("Deck preset", int(clone_from))

    new_id = col.decks.add_config_returning_id(name, source)
    return col.decks.get_config(int(new_id))


@as_collection_op
def patch_deck_config(col: Collection, config_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
    conf = _config(col, int(config_id))
    if conf is None:
        raise ResourceNotFoundError("Deck preset", int(config_id))
    merged = _merge(conf, updates)
    if merged.get("name") != conf.get("name"):
        ensure_name_free(
            "Preset",
            merged.get("name"),
            [c["name"] for c in col.decks.all_config() if int(c["id"]) != int(config_id)],
        )
    merged["id"] = int(config_id)
    col.decks.update_config(merged)
    return col.decks.get_config(int(config_id))


@as_collection_op
def replace_deck_config(col: Collection, conf: Dict[str, Any]) -> bool:
    try:
        config_id = int(conf["id"])
    except (KeyError, TypeError, ValueError):
        return False
    if _config(col, config_id) is None:
        return False
    payload = dict(conf)
    payload["id"] = config_id
    col.decks.update_config(payload)
    return True


@as_collection_op
def delete_deck_config(col: Collection, config_id: int) -> bool:
    if int(config_id) == DEFAULT_CONFIG_ID:
        raise ValidationError("Cannot delete the default deck preset")
    if _config(col, int(config_id)) is None:
        raise ResourceNotFoundError("Deck preset", int(config_id))
    # Anki reassigns every deck using it back to the default.
    col.decks.remove_config(int(config_id))
    return True
