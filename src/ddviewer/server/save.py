"""The checks of a save of the Viewer's table (Issue #561), its default path and its temporary name.

A save writes the table (the dataset's files with the transforms' columns)
to a new Parquet file the user chooses. It never overwrites a file the
table reads or was made from (`ddviewer.shared.transforms.read_files`): two
paths name the same file when `os.path.samefile` says so, or, when either
is missing, when their normalized absolute paths are equal. The extension is
the user's, neither added nor changed. Each check raises `ValueError` with
what the page is told.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path


def default_path(opened: str) -> str:
    """Return the file the dialog of a save offers first.

    Parameters
    ----------
    opened : str
        The opened Parquet file or folder.

    Returns
    -------
    str
        ``<its name without the extension>_transformed.parquet`` in the
        folder that holds it (for a folder, its parent), as an absolute path.
    """
    path = Path(os.path.abspath(opened))
    return str(path.parent / f"{path.stem}_transformed.parquet")


def temporary_file(path: str) -> Path:
    """Return the name a save writes under before it is renamed to `path`.

    Parameters
    ----------
    path : str
        The file chosen.

    Returns
    -------
    pathlib.Path
        ``<path>.<the process's id>.tmp``, in the same folder, so that the
        rename (`os.replace`) never crosses drives.
    """
    return Path(f"{path}.{os.getpid()}.tmp")


def move_into(temporary: Path, path: str, overwrite: bool) -> None:
    """Give the temporary file of a save the name chosen.

    Without `overwrite`, a file made at `path` while the save was written
    (another window's save) is never replaced: the name is taken by a call
    that fails when it exists (``os.rename`` on Windows, ``os.link`` then
    removing the temporary name elsewhere).

    Parameters
    ----------
    temporary : pathlib.Path
        The file written.
    path : str
        The file chosen.
    overwrite : bool
        Whether a file at `path` may be replaced (``os.replace``).

    Raises
    ------
    FileExistsError
        Without `overwrite`, when something is at `path`; the temporary
        file is left.
    OSError
        When the file cannot be renamed.
    """
    if overwrite:
        os.replace(temporary, path)
    elif os.name == "nt":
        os.rename(temporary, path)
    else:
        os.link(temporary, path)
        temporary.unlink()


def _same(path: str, other: str) -> bool:
    """Return whether two paths name the same file."""
    try:
        return os.path.samefile(path, other)
    except OSError:
        return os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(other))


def check_target(path: str, read: Sequence[str]) -> None:
    """Refuse the file chosen when it is not an absolute path, its folder is missing, or the table reads it.

    Parameters
    ----------
    path : str
        The file chosen, as sent.
    read : sequence of str
        The files the table reads or was made from.

    Raises
    ------
    ValueError
        ``Path is required.`` for a blank path, ``Path must be absolute:
        <path>``, ``Folder not found: <folder>``, or ``Cannot overwrite a
        file the table reads: <path>``; in this order.
    """
    if not path.strip():
        raise ValueError("Path is required.")
    if not os.path.isabs(path):
        raise ValueError(f"Path must be absolute: {path}")
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise ValueError(f"Folder not found: {folder}")
    if any(_same(path, other) for other in read):
        raise ValueError(f"Cannot overwrite a file the table reads: {path}")
