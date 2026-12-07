"""The dataset a Viewer opens: one Parquet file or folder, whether it can be opened, its files and its name.

A folder is read with its subfolders, as ddviz's ``--recursive``; the names
of hive partitions (``year=2024``) do not become columns, since the reader
gets the list of files. The files and their order follow ddviz's rules
(`ddcommon.shared.inputs`).
"""

from __future__ import annotations

from pathlib import Path

from ddcommon.shared.inputs import has_parquet_files, input_label, parquet_files


def open_problem(path: str) -> str | None:
    """Return why a path cannot be opened, or None when it can.

    Parameters
    ----------
    path : str
        The Parquet file or folder.

    Returns
    -------
    str or None
        ``"<path>" was not found.`` for a path that does not exist,
        ``No .parquet files in "<path>" or its subfolders.`` for a folder
        without a Parquet file to read, as ddviz's chooser words them; None
        otherwise (a file is not checked further: the table tells when it
        cannot be read).
    """
    if not Path(path).exists():
        return f'"{path}" was not found.'
    if not has_parquet_files([path], True):
        return f'No .parquet files in "{path}" or its subfolders.'
    return None


def dataset_files(path: str) -> list[str]:
    """Return the Parquet files of a dataset, in the order they are read as one table.

    Parameters
    ----------
    path : str
        The Parquet file or folder, which exists.

    Returns
    -------
    list of str
        Absolute paths: the file itself, or the folder's files and those of
        its subfolders in natural order.
    """
    return [str(f.resolve()) for f in parquet_files([Path(path)], recursive=True)]


def dataset_label(path: str) -> str:
    """Return the name of a dataset in the window's title: the name of its file or folder.

    Parameters
    ----------
    path : str
        The Parquet file or folder.

    Returns
    -------
    str
        The name.
    """
    return input_label([path])
