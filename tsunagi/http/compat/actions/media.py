"""
AnkiConnect compatibility handlers for media actions.

Thin translations over the same adapters the native /v1/media routes use;
the only compat-specific work is base64 and AnkiConnect's return quirks
(null for a skipHash match, false for a missing file).
"""

import base64
import hashlib
import os
import unicodedata
from typing import Any, List, Optional

from pydantic import BaseModel

from ....adapters.anki.media import (
    delete_media_file,
    list_media,
    match_media_name,
    media_dir_path,
    resolve_media_path,
    store_media_as_named,
)
from ....shared.compat_errors import MEDIA_NO_SOURCE
from ....shared.permissions import current_denial, permitted
from ..registry import registry

# Anki's legacy media.stripIllegal character class, which AnkiConnect applies
# to retrieveMediaFile filenames.
_ILLEGAL = set('[]><:"/?*^\\|\0\r\n')


class StoreMediaFileParams(BaseModel):
    filename: Any = ...
    data: Any = None
    path: Any = None
    url: Any = None
    skipHash: Any = None
    # Upstream uses Python truthiness, including nonempty strings and containers.
    deleteExisting: Any = True


class FilenameParams(BaseModel):
    filename: str


class PatternParams(BaseModel):
    pattern: str = "*"


@registry.register("storeMediaFile", params=StoreMediaFileParams, permission="write:media")
def ac_storeMediaFile(p: StoreMediaFileParams) -> Optional[str]:
    try:
        if not (p.data or p.path or p.url):
            raise ValueError(MEDIA_NO_SOURCE)

        if p.data:
            data = base64.b64decode(p.data)
        elif p.path:
            if not permitted("local_files"):
                raise ValueError(
                    "local 'path' uploads are disabled; " + current_denial("local_files")
                )
            with open(p.path, "rb") as fh:
                data = fh.read()
        else:
            from ....adapters.downloads import download_media

            data = download_media(p.url)

        # skipHash: the caller already has this content, so store nothing.
        if p.skipHash is not None and hashlib.md5(data).hexdigest() == p.skipHash:
            return None

        if p.deleteExisting and not isinstance(p.filename, str):
            # Upstream's deletion protobuf rejects the type before writeData.
            raise TypeError("bad argument type for built-in operation")
        return store_media_as_named(os.fspath(p.filename), data, bool(p.deleteExisting))
    except TypeError as exc:
        raise ValueError(str(exc)) from exc


@registry.register("retrieveMediaFile", params=FilenameParams, permission="read:media")
def ac_retrieveMediaFile(p: FilenameParams) -> Any:
    # AnkiConnect normalizes rather than rejecting, and answers `false`
    # (not null) when the file is absent.
    name = os.path.basename(p.filename)
    name = unicodedata.normalize("NFC", name)
    name = "".join(c for c in name if c not in _ILLEGAL)
    if not name:
        return False
    path = resolve_media_path(name)
    if path is None:
        return False
    with open(path, "rb") as fh:
        return base64.b64encode(fh.read()).decode("ascii")


@registry.register("getMediaFilesNames", params=PatternParams, permission="read:media")
def ac_getMediaFilesNames(p: PatternParams) -> List[str]:
    import fnmatch

    if not any(c in p.pattern for c in "*?["):  # a name, often a check before storing
        found = match_media_name(p.pattern)
        if found is not None:
            return found
    return sorted(name for name, _size, _mtime in list_media() if fnmatch.fnmatch(name, p.pattern))


@registry.register("deleteMediaFile", params=FilenameParams, permission="write:media")
def ac_deleteMediaFile(p: FilenameParams) -> None:
    delete_media_file(p.filename)
    return None


@registry.register("getMediaDirPath", permission="read:media")
def ac_getMediaDirPath(_params: Any) -> str:
    return media_dir_path()
