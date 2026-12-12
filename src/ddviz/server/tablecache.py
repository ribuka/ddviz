"""Where the selection table's reader keeps its caches of sorts and filters, and the table's copy of the input, and their removal.

The reader (`awesome_datatable_large.reader.LargeTableReader`) writes the
row numbers of each sort and filter of the table as a Parquet file under the
directory the application gives, and never removes one. The directory is
``table`` in the input's folder of the column cache. A selection's files
are of no use to another selection (the hidden column of the selected rows
is part of every filter), and on 100M rows take about 300MB each, so the
server empties the directory when the selection changes, on Load and when
it stops.

The copy of the input the table reads its rows from once it is made
(`ddviz.compute.tablecopy`) is in ``tablecopy`` beside it: one copy serves
every selection and local filter, so it is kept when they change, and goes
on Load and when the server stops (a Load of another data is a new
server: the one before stops). The unfinished file of a copy stopped
before its end goes before the copy is made again, and once it is stopped
(`remove_unfinished`, `ddviz.server.tablecopier`).
"""

from __future__ import annotations

import contextlib
import shutil
from pathlib import Path

# Names of the directories in the input's folder of the column cache: the
# caches of sorts and filters, and the copy of the input.
TABLE_DIR = "table"
COPY_DIR = "tablecopy"
#: Last part of the name of the component's temporary file of a copy.
UNFINISHED_SUFFIX = ".tmp"


def table_dir(cache_dir: Path) -> Path:
    """Return the directory of the table's caches of an input.

    Parameters
    ----------
    cache_dir : pathlib.Path
        The input's folder of the column cache (`ddviz.shared.cache.ColumnCache.dir`).

    Returns
    -------
    pathlib.Path
        The directory, which may not exist yet.
    """
    return cache_dir / TABLE_DIR


def copy_dir(cache_dir: Path) -> Path:
    """Return the directory of the table's copy of an input.

    Parameters
    ----------
    cache_dir : pathlib.Path
        The input's folder of the column cache (`ddviz.shared.cache.ColumnCache.dir`).

    Returns
    -------
    pathlib.Path
        The directory, which may not exist yet.
    """
    return cache_dir / COPY_DIR


def clear_table_dir(directory: Path) -> None:
    """Remove what the directory of the table's caches (or of its copy) holds.

    A file a running task of the table holds open cannot be removed on
    Windows: it is left for the next time, as the column cache leaves its
    parts (`ddviz.shared.cache.evict`).

    Parameters
    ----------
    directory : pathlib.Path
        The directory (`table_dir` or `copy_dir`); nothing when it does not
        exist.
    """
    if not directory.is_dir():
        return
    for path in directory.iterdir():
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
            continue
        try:
            path.unlink()
        except (FileNotFoundError, PermissionError):
            continue


def remove_unfinished(directory: Path) -> None:
    """Remove the component's temporary files of copies that a killed worker left in the directory of the table's copy.

    The component writes a copy to ``<name of the copy without
    .parquet>.<16 hex digits>.tmp`` and renames it when it is whole
    (``LargeTableReader.copy_path``); a worker killed meanwhile leaves the
    file. A file still open (in a process being killed) is left for the
    next time.

    Parameters
    ----------
    directory : pathlib.Path
        The directory of the copy (`copy_dir`); nothing when it does not
        exist.
    """
    if not directory.is_dir():
        return
    for path in directory.glob(f"*{UNFINISHED_SUFFIX}"):
        with contextlib.suppress(OSError):
            path.unlink()
