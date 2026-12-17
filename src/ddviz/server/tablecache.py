"""Where the tables keep their caches of sorts and filters, and their removal.

The reader (`awesome_datatable_large.reader.LargeTableReader`) writes the
row numbers of each sort and filter of the table as a Parquet file under the
directory the application gives, and never removes one. The directory is a
folder of each table under ``table`` in the input's folder of the column
cache: ``selection-<name>`` for a selection's layer (`selection_table`),
``all-<n>`` for a registration of the table of every row
(`every_row_table`). A table's files are of no use to another table (the
hidden column of the rows shown is part of every filter), and on 100M rows
take about 300MB each.

On Load and when the server stops, ``table`` is emptied.
When a table stops being shown (a new box, the selection ended, the table
of every row registered again), only the folders of the tables no graph
tab shows are removed (`table_entries`, `clear_table_entries`): a read of a
table still shown, or of the old selection while the new box's task runs,
would fail without its files (Issue #782).
"""

from __future__ import annotations

import shutil
from collections.abc import Collection
from pathlib import Path

# Name of the directory in the input's folder of the column cache.
TABLE_DIR = "table"


def table_dir(cache_dir: Path) -> Path:
    """Return the directory of the tables' caches of an input.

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


def selection_table(layer_out: Path) -> str:
    """Return the name of the folder of the caches of a selection's table.

    Parameters
    ----------
    layer_out : pathlib.Path
        The directory of the selection task's result (`ddviz.server.results.Layer.out`),
        whose name no other layer of the server has.

    Returns
    -------
    str
        ``selection-<name>``.
    """
    return f"selection-{layer_out.name}"


def every_row_table(generation: int) -> str:
    """Return the name of the folder of the caches of a registration of the table of every row.

    Parameters
    ----------
    generation : int
        The registration's number (`ddviz.server.results.AllRows.generation`),
        which no other registration of any graph tab has.

    Returns
    -------
    str
        ``all-<generation>``.
    """
    return f"all-{generation}"


def table_entries(directory: Path) -> list[Path]:
    """Return what the directory of the tables' caches holds.

    Parameters
    ----------
    directory : pathlib.Path
        The directory (`table_dir`).

    Returns
    -------
    list of pathlib.Path
        Its folders and files; none when it does not exist.
    """
    return list(directory.iterdir()) if directory.is_dir() else []


def clear_table_entries(entries: list[Path], keep: Collection[str] = ()) -> None:
    """Remove entries of the directory of the tables' caches, but the folders named in `keep`.

    A file a running task of the table holds open cannot be removed on
    Windows: it is left for the next time, as the column cache leaves its
    parts (`ddviz.shared.cache.evict`). A file that is not in a table's
    folder (left by an earlier version) is removed too.

    Parameters
    ----------
    entries : list of pathlib.Path
        The entries (`table_entries`).
    keep : collection of str
        The names of the folders of the tables shown (`selection_table`,
        `every_row_table`).
    """
    for path in entries:
        if path.is_dir():
            if path.name not in keep:
                shutil.rmtree(path, ignore_errors=True)
            continue
        try:
            path.unlink()
        except (FileNotFoundError, PermissionError):
            continue

