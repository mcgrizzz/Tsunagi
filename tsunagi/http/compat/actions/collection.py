import os
from pathlib import PureWindowsPath
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from ....adapters.anki.collection import (
    active_profile,
    list_profiles,
    load_profile,
    reload_collection,
    sync_collection,
)
from ....shared.compat_options import on_or_off
from ....shared.permissions import current_denial, permitted
from ..registry import registry


class LoadProfileParams(BaseModel):
    name: str


class ExportPackageParams(BaseModel):
    deck: Any = ...
    path: Any = ...
    includeSched: Any = False


class ImportPackageParams(BaseModel):
    path: Any = ...


@registry.register("getProfiles", permission="read:collection")
def ac_getProfiles(_params: Optional[Dict[str, Any]] = None) -> List[str]:
    return list_profiles()


@registry.register("getActiveProfile", permission="read:collection")
def ac_getActiveProfile(_params: Optional[Dict[str, Any]] = None) -> Optional[str]:
    return active_profile()


@registry.register("loadProfile", params=LoadProfileParams, permission="manage")
def ac_loadProfile(p: LoadProfileParams) -> bool:
    return load_profile(p.name)


@registry.register("sync", permission="sync")
def ac_sync(_params: Optional[Dict[str, Any]] = None) -> None:
    sync_collection()
    return None


@registry.register("reloadCollection", permission="manage")
def ac_reloadCollection(_params: Optional[Dict[str, Any]] = None) -> None:
    reload_collection()
    return None


def _new_package_without_folder(path: Any) -> bool:
    if not isinstance(path, str):
        return False
    # Windows rules on every system: they also catch drives and "file:stream" names.
    name = PureWindowsPath(path).name
    return (
        path in (name, f"./{name}")
        and ":" not in name
        and name.lower().endswith(".apkg")
        and not os.path.lexists(path)
    )


@registry.register("exportPackage", params=ExportPackageParams, permission="manage")
def ac_exportPackage(p: ExportPackageParams) -> bool:
    from ....adapters.anki.compat import export_package_legacy

    # logseq-anki-sync backs up this way from Logseq's website before it changes a
    # note type, and carries on if the backup is refused.
    if not permitted("local_files") and not _new_package_without_folder(p.path):
        raise ValueError(
            "without local_files, 'path' can only be a new .apkg file name with no folder; "
            + current_denial("local_files")
        )
    return export_package_legacy(p.deck, p.path, on_or_off(p.includeSched, "includeSched"))


@registry.register("importPackage", params=ImportPackageParams, permission="manage")
def ac_importPackage(p: ImportPackageParams) -> bool:
    from ....adapters.anki.compat import import_package_legacy

    if not permitted("local_files"):
        raise ValueError("importing by 'path' is disabled; " + current_denial("local_files"))
    return import_package_legacy(p.path)
