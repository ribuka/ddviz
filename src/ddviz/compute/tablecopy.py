"""The large table's copy of the input: every column of the source files written again with small row groups, made in a process of its own, which the table's reads read once it is made.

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

The maker runs in a task of its own (`run_table_copy`, the ``tablecopy``
pool: `ddviz.server.tablecopier`), not in the process of the table's reads,
which a newer read, a cancel, or the table hidden kills: a copy not whole
would then start over (Issue #646). The copy waits while a read of the
table runs, as the component's copy waits for the reads of its own reader:
the reads hold their process's mark (`reading`), which the task looks at
(`ddviz.compute.readmarks`). The reads find the copy made by its file
(`made_copy`).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
from collections.abc import Generator
from pathlib import Path

import polars as pl
from awesome_datatable_large.reader import LargeTableReader

from ddviz.compute.progress import Emit
from ddviz.compute.readmarks import ReadWatch, marked
from ddviz.compute.rowscan import scan_source
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import SourceFiles, TableCopy, TableCopyTask

#: Directory of the marks of the table's reads, in the copy's directory.
READS_DIR = "reads"
# Seconds between two looks of the task at the marks and at its copy. The
# copy takes its next batch half a second after the last read ended
# (``COPY_RESUME_DELAY`` of the component), so a read is seen well before.
LOOK_INTERVAL = 0.05
# The states of the maker's copy while it is made (``copy_state``).
_MAKING = ("waiting", "building")

# The file of the copy, by the copy's directory and key (`copy_key`).
_path: tuple[tuple[str, str], Path] | None = None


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


def _copy_path(copy: TableCopy) -> Path:
    """Return the file of the copy, made or not.

    The component names the copy of a frame by its directory and key
    alone (``LargeTableReader.copy_path``), so a reader of an empty frame
    with them, which makes nothing (``copy_mode="never"``), names it.
    """
    global _path
    found = (copy.dir, copy_key(copy.source))
    if _path is None or _path[0] != found:
        reader = LargeTableReader(pl.LazyFrame(), cache_dir=copy.dir, cache_key=found[1], copy_mode="never")
        _path = (found, reader.copy_path())
    return _path[1]


def made_copy(copy: TableCopy | None) -> str | None:
    """Return the copy's file once it is made.

    Parameters
    ----------
    copy : TableCopy or None
        Where the copy is made and its source files.

    Returns
    -------
    str or None
        The file; None while the copy is made, when it cannot be made, or
        without `copy`.
    """
    if copy is None:
        return None
    path = _copy_path(copy)
    return str(path) if path.exists() else None


@contextlib.contextmanager
def reading(copy: TableCopy | None) -> Generator[None]:
    """Hold this process's mark while a read of the table runs, so that the copy being made waits for it.

    Parameters
    ----------
    copy : TableCopy or None
        The read's copy (`ddviz.shared.tasks.LargeTableTask.copy`); None
        holds no mark.
    """
    if copy is None:
        yield
        return
    with marked(Path(copy.dir) / READS_DIR):
        yield


class _Maker(LargeTableReader):
    """The component's reader that makes the copy, counting the reads of the table the marks tell of as its own reads, so that its copy waits for them.

    The component's copy takes its next batch only once none of its
    reader's reads has run for half a second (``LargeTableReader.read``,
    docs/spec.md, "表の写し"). The table's reads run in another process,
    so they are counted here as ``LargeTableReader.read`` counts its own:
    the component has no public call for it. The marks are looked at
    every `LOOK_INTERVAL` (`look`), and also right before each wait of the
    copy (``_yield_to_reads``), so that the first batch, taken as soon as
    the reader is made, waits for a read that runs already.

    Parameters
    ----------
    copy : TableCopy
        Where the copy is made and its source files.
    watch : ReadWatch
        The marks of the reads.
    """

    def __init__(self, copy: TableCopy, watch: ReadWatch) -> None:
        # Set before the component's reader is made: it starts the copy.
        self._watch = watch
        # Whether a read of the table is counted now.
        self._counted = False
        frame = scan_source(copy.source, list(copy.source.dtypes))
        super().__init__(frame, cache_dir=copy.dir, cache_key=copy_key(copy.source), copy_mode="background")

    def look(self) -> None:
        """Count a read that runs, and end it (or one that ran between two looks) once it ended."""
        with self._lock:
            running, ended = self._watch.look()
            if running == self._counted and not ended:
                return
            if running != self._counted:
                self._reads += 1 if running else -1
                self._counted = running
            if not running:
                self._last_read = time.monotonic()
            self._reads_changed.notify_all()

    def _yield_to_reads(self) -> None:
        """Look at the marks, then wait as the component's copy waits for the reads."""
        self.look()
        super()._yield_to_reads()


def make_copy(copy: TableCopy) -> str:
    """Make the copy, waiting while a read of the table runs, and return its file.

    Parameters
    ----------
    copy : TableCopy
        Where the copy is made and its source files.

    Returns
    -------
    str
        The copy's file (made already, or made here).

    Raises
    ------
    RuntimeError
        If the copy could not be made, or the files changed meanwhile.
    """
    watch = ReadWatch(Path(copy.dir) / READS_DIR)
    try:
        maker = _Maker(copy, watch)
        try:
            while (state := maker.copy_state()) in _MAKING:
                maker.look()
                time.sleep(LOOK_INTERVAL)
        finally:
            maker.close()
    finally:
        watch.close()
    if state != "ready":
        raise RuntimeError(f"the copy of the input was not made ({state})")
    return str(maker.copy_path())


def run_table_copy(task: TableCopyTask, out: Path, _emit: Emit) -> None:
    """Make the copy of the input and write its file as the manifest, ``{"kind": "table_copy", "path"}``.

    Parameters
    ----------
    task : TableCopyTask
        The copy to make.
    out : pathlib.Path
        Directory to write the manifest into.
    _emit : callable
        Receives progress messages: none is sent, since nobody follows the
        copy's progress (the ``tablecopy`` pool's is not streamed).
    """
    write_manifest(out, {"kind": "table_copy", "path": make_copy(task.copy)})
