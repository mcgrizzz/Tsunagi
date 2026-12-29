"""
Media changes are not part of Anki's undo stack (add_file/write_data return a filename, not
OpChanges).
"""

import fnmatch
import os
import unicodedata
import uuid
from typing import List, Optional, Tuple

from anki.collection import Collection

from ...shared.errors import ValidationError
from ...shared.schemas.media import sanitize_media_filename
from ..ops import as_query_op


def _contained_path(col: Collection, filename: str) -> str:
    root = os.path.realpath(col.media.dir())
    full = os.path.realpath(os.path.join(root, filename))
    if os.path.commonpath([full, root]) != root:
        raise ValidationError("filename escapes the media folder")
    return full


@as_query_op
def media_dir_path(col: Collection) -> str:
    return col.media.dir()


@as_query_op
def list_media(col: Collection) -> List[Tuple[str, int, int]]:
    root = col.media.dir()
    out: List[Tuple[str, int, int]] = []
    with os.scandir(root) as entries:
        for entry in entries:
            if not entry.is_file():
                continue
            stat = entry.stat()
            out.append((entry.name, int(stat.st_size), int(stat.st_mtime)))
    return out


# Windows matches names in any case, and so does fnmatch there (it normalizes both).
_NAMES_IGNORE_CASE = os.name == "nt"


@as_query_op
def match_media_name(col: Collection, name: str) -> Optional[List[str]]:
    """macOS' file system finds any case; fnmatch there doesn't."""
    if not name or os.sep in name or (os.altsep and os.altsep in name):
        return []
    path = os.path.join(col.media.dir(), name)
    if not os.path.lexists(path):
        return []
    if _NAMES_IGNORE_CASE and os.path.isfile(path) and not os.path.islink(path):
        stored = os.path.basename(os.path.realpath(path))  # Windows gives the stored case
        if fnmatch.fnmatch(stored, name):
            return [stored]
    return None


@as_query_op
def resolve_media_path(col: Collection, filename: str) -> Optional[str]:
    name = sanitize_media_filename(filename)
    path = _contained_path(col, name)
    return path if os.path.isfile(path) else None


def write_media(col: Collection, filename: str, data: bytes) -> Tuple[str, bool]:
    """Anki renames on a name collision with different content"""
    name = sanitize_media_filename(filename)
    _contained_path(col, name)
    stored = col.media.write_data(name, data)
    return stored, stored != name


@as_query_op
def store_media_bytes(col: Collection, filename: str, data: bytes) -> Tuple[str, bool]:
    return write_media(col, filename, data)


def _name_to_replace(col: Collection, name: str) -> Optional[str]:
    """The name itself, or its lowercase form, which is how Anki stores a new name."""
    if os.path.basename(name) != name:
        return None
    root = col.media.dir()
    lower = name.lower()
    files = [
        n
        for n in (name, lower)
        if os.path.lexists(os.path.join(root, n)) and os.path.isfile(_contained_path(col, n))
    ]
    if not files:
        return None
    # The listing gives each name in its real case, and has no "a.png " when Windows opens a.png.
    # macOS can list a decomposed name.
    stored = {unicodedata.normalize("NFC", n) for n in os.listdir(root)}
    if name in files and name in stored:
        return name
    return lower if lower in files and lower in {n.lower() for n in stored} else None


def _replace_media(col: Collection, name: str, data: bytes) -> None:
    """After a failed write, the old file is still in place or in Anki's trash."""
    written = f"{col.media.dir()}.{uuid.uuid4().hex}.tmp"
    try:
        with open(written, "xb") as fh:
            fh.write(data)
        col.media.trash_files([name])
        os.replace(written, os.path.join(col.media.dir(), name))
    finally:
        if os.path.exists(written):
            os.remove(written)
    # trash_files recorded a deletion to sync. Anki finds this content already stored under the
    # name, and records that instead.
    col.media.write_data(name, data)


def write_media_as_sent(
    col: Collection, filename: str, data: bytes, *, delete_existing: bool
) -> str:
    """
    AnkiConnect's storeMediaFile: Anki names a new file from the name's last path part, dropping
    what it can't store. delete_existing replaces a stored file and keeps its name, so notes that
    use it still find it. A name with folders replaces nothing: the media folder is flat.
    """
    if delete_existing:
        existing = _name_to_replace(col, unicodedata.normalize("NFC", filename))
        if existing is not None:
            _replace_media(col, existing, data)
            return existing
    return col.media.write_data(os.path.basename(filename), data)


@as_query_op
def store_media_as_sent(
    col: Collection, filename: str, data: bytes, *, delete_existing: bool
) -> str:
    return write_media_as_sent(col, filename, data, delete_existing=delete_existing)


@as_query_op
def delete_media_file(col: Collection, filename: str) -> bool:
    name = sanitize_media_filename(filename)
    path = _contained_path(col, name)
    if not os.path.isfile(path):
        return False
    col.media.trash_files([name])
    return True
