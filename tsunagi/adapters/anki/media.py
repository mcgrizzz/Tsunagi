"""
Media folder access.

All of these use @as_query_op, never @as_collection_op: media changes are not
part of Anki's undo stack (add_file/write_data return a filename, not
OpChanges), so a CollectionOp would push a no-op undo entry and fire a
spurious UI refresh on every upload. Anki's own editor calls these the same
way. QueryOp still gives us the worker thread, the mw.col guard and the
operation timeout.
"""
import fnmatch
import os
from typing import List, Optional, Tuple

from anki.collection import Collection

from ...shared.errors import ValidationError
from ...shared.schemas.media import sanitize_media_filename
from ..ops import as_query_op


def _contained_path(col: Collection, filename: str) -> str:
    """
    Resolve a validated filename inside the media dir, refusing anything that
    escapes it. The name rules can't catch a symlink *inside* the media
    folder pointing outside it, so this check is not redundant.
    """
    root = os.path.realpath(col.media.dir())
    full = os.path.realpath(os.path.join(root, filename))
    if os.path.commonpath([full, root]) != root:
        raise ValidationError("filename escapes the media folder")
    return full


@as_query_op
def media_dir_path(col: Collection) -> str:
    """Absolute path of the collection's media folder."""
    return col.media.dir()


@as_query_op
def list_media(col: Collection) -> List[Tuple[str, int, int]]:
    """(filename, size, mtime) for every file in the media folder."""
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
    """list_media()'s names that fnmatch.fnmatch matches with `name`, a pattern
    without wildcards, without listing the folder when one check can tell
    (6.174): [] when nothing has that name, [the stored name] for a file
    found on Windows. None when only the listing can tell: a link, a folder,
    or a name found elsewhere, where the stored case must match too (macOS'
    file system finds any case; fnmatch there doesn't)."""
    if not name or os.sep in name or (os.altsep and os.altsep in name):
        return []   # the listing's names never hold a separator
    path = os.path.join(col.media.dir(), name)
    if not os.path.lexists(path):
        return []
    if _NAMES_IGNORE_CASE and os.path.isfile(path) and not os.path.islink(path):
        stored = os.path.basename(os.path.realpath(path))   # Windows gives the stored case
        if fnmatch.fnmatch(stored, name):
            return [stored]
    return None


@as_query_op
def resolve_media_path(col: Collection, filename: str) -> Optional[str]:
    """Absolute path of an existing media file, or None."""
    name = sanitize_media_filename(filename)
    path = _contained_path(col, name)
    return path if os.path.isfile(path) else None


def write_media(col: Collection, filename: str, data: bytes) -> Tuple[str, bool]:
    """
    Write bytes to the media folder. Returns (actual_filename, renamed) -
    Anki renames on a name collision with different content, and the caller
    needs the real name to reference the file. A plain function, so a
    collection operation (note attachments) can call it without nesting ops.
    """
    name = sanitize_media_filename(filename)
    _contained_path(col, name)
    stored = col.media.write_data(name, data)
    return stored, stored != name


@as_query_op
def store_media_bytes(col: Collection, filename: str, data: bytes) -> Tuple[str, bool]:
    return write_media(col, filename, data)


@as_query_op
def store_media_as_named(col: Collection, filename: str, data: bytes, delete_existing: bool) -> str:
    """
    AnkiConnect's storeMediaFile, which stores through Anki's legacy
    writeData: the name's last path part (os.path.basename), then write_data
    strips what it can't store (':' ...), instead of the name being refused.
    delete_existing removes a file of that name first, only for a name that
    is already a plain filename: trash_files joins the name onto the media
    folder as given, and the folder is flat, so another name has nothing
    there to delete.
    """
    if delete_existing:
        try:
            name = sanitize_media_filename(filename)
        except ValidationError:
            pass
        else:
            if os.path.isfile(_contained_path(col, name)):
                col.media.trash_files([name])
    return col.media.write_data(os.path.basename(filename), data)


@as_query_op
def delete_media_file(col: Collection, filename: str) -> bool:
    name = sanitize_media_filename(filename)
    path = _contained_path(col, name)
    if not os.path.isfile(path):
        return False
    col.media.trash_files([name])
    return True
