"""The large table's copy of the input: every column of the source files written again with small row groups, which the table's reads read once it is made.

`awesome_datatable_large`'s reader makes a copy of its table in a
background thread (``copy_mode="background"``): every column of the table
in its order, with row groups of 16,384 rows, so that reading rows by their
numbers decodes small row groups. The table's reads use readers of frames
of the columns they read, with the hidden column of the rows shown
(`ddviz.compute.tasks.largetable`), whose copies would hold those columns
alone and be made again for every condition. So the copy here is made by a
reader of its own (the maker), over every column of the source files
(`ddviz.compute.rowscan.scan_source`): one copy of the input, made in the
copy's own directory (`ddviz.server.tablecache.copy_dir`), whatever the
table shows. Once it is made, the table's frames read the columns of the
source files from it (`ddviz.compute.tableframe.table_frame`).

The maker lives in the process of the table's reads (the ``tableread``
pool, whose worker stays: `ddviz.server.broker`), one per process. The
copy waits while a read of the table runs (`reading`), as the component's
copy waits for the reads of its own reader. A worker stopped (killed)
before the copy is whole leaves the component's temporary file: the next
maker removes it before it starts (`_remove_unfinished`).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
from collections.abc import Generator
from pathlib import Path

from awesome_datatable_large.reader import LargeTableReader

from ddviz.compute.rowscan import scan_source
from ddviz.shared.tasks import SourceFiles, TableCopy

#: Last part of the name of the component's temporary file of a copy.
UNFINISHED_SUFFIX = ".tmp"

# The maker of the copy in this process, with its directory and key.
_maker: tuple[tuple[str, str], LargeTableReader] | None = None


def copy_key(source: SourceFiles) -> str:
    """Return the key of the data of the copy: the files, the columns and their types.

    Parameters
    ----------
    source : SourceFiles
        The source files with the columns of the copy (`TableCopy.source`).

    Returns
    -------
    str
        SHA-256 in hex of the paths, sizes and modification times of the
        files, and of the columns with their types and kinds of added
        columns. The table's condition and its columns are not part of it:
        they never make the copy again.
    """
    files = []
    for path in source.paths:
        stat = os.stat(path)
        files.append([path, stat.st_size, stat.st_mtime_ns])
    key = {"files": files, "dtypes": source.dtypes, "generated": source.generated}
    text = json.dumps(key, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _remove_unfinished(directory: Path) -> None:
    """Remove the temporary files of copies a worker killed before their end left in `directory`.

    A file still open (in a process being killed) is left for the next
    maker.
    """
    for path in directory.glob(f"*{UNFINISHED_SUFFIX}"):
        with contextlib.suppress(OSError):
            path.unlink()


def _stop() -> None:
    """Stop the maker of this process, if any (`LargeTableReader.close`), and drop it."""
    global _maker
    if _maker is not None:
        _maker[1].close()
        _maker = None


def ready_copy(copy: TableCopy | None) -> str | None:
    """Start the copy when it is not started in this process, and return it once it is made.

    Parameters
    ----------
    copy : TableCopy or None
        Where the copy is made and its source files; None stops the copy
        being made in this process (its temporary file is removed; a copy
        made is kept).

    Returns
    -------
    str or None
        The copy's file when it is made; None while it is made, when it
        cannot be made, or without `copy`.
    """
    global _maker
    if copy is None:
        _stop()
        return None
    found = (copy.dir, copy_key(copy.source))
    if _maker is None or _maker[0] != found:
        _stop()
        _remove_unfinished(Path(copy.dir))
        frame = scan_source(copy.source, list(copy.source.dtypes))
        _maker = (found, LargeTableReader(frame, cache_dir=copy.dir, cache_key=found[1], copy_mode="background"))
    maker = _maker[1]
    return str(maker.copy_path()) if maker.copy_state() == "ready" else None


@contextlib.contextmanager
def reading() -> Generator[None]:
    """Count a read of the table as a read of the maker while it runs, so that the copy waits for it.

    The component's copy takes its next batch of rows only once none of
    its reader's reads has run for half a second
    (``LargeTableReader.read``, docs/spec.md, "表の写し"). The table's reads
    use other readers, so they are counted on the maker here as
    ``LargeTableReader.read`` counts its own: the component has no public
    call for it. Without a maker, nothing is counted.
    """
    maker = None if _maker is None else _maker[1]
    if maker is None:
        yield
        return
    with maker._lock:
        maker._reads += 1
    try:
        yield
    finally:
        with maker._lock:
            maker._reads -= 1
            maker._last_read = time.monotonic()
            maker._reads_changed.notify_all()
