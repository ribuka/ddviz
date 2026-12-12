"""Marks of the table's reads, seen from another process: whether a read runs, and whether one ended since the last look.

The copy of the input is made in a process of its own
(`ddviz.compute.tablecopy`), and waits while a read of the table runs, as
the component's copy waits for its own reader's reads. The reads run in
the process of the ``tableread`` pool, which a newer read or a cancel
kills. Each such process has a mark: a file named after its process id in
a directory of marks. A read holds the lock of its process's mark while it
runs (`marked`), and adds one to the count of reads ended in the file when
it ends. The OS releases the lock of a process killed in a read, so a
killed read never holds the copy. The process of the copy looks at every
mark of the directory (`ReadWatch`).
"""

from __future__ import annotations

import contextlib
import os
import struct
import sys
import time
from collections.abc import Generator
from pathlib import Path

# The byte the lock of a mark covers on Windows (elsewhere the lock is of
# the whole file, ``flock``), and where the count of reads ended is: after
# it, so that a look at the count is not refused while a read holds the
# lock (Windows refuses to read bytes another handle locked). Both locks
# belong to the opened file, not to the process: two openings in one
# process exclude each other as two processes do.
_LOCKED_AT = 0
_COUNT_AT = 8
_COUNT = struct.Struct("<Q")
# Seconds between the tries of a read to take its lock, which a look of the
# process of the copy holds for an instant.
_RETRY = 0.001

# The mark of this process, with its directory.
_mark: tuple[Path, ReadMark] | None = None


def _open(path: Path) -> int:
    """Open a mark, made when missing, for reading and writing bytes."""
    return os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))


def _try_lock(fd: int) -> bool:
    """Take the lock of a mark if no other process holds it; return whether it was taken."""
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, _LOCKED_AT, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    """Release the lock of a mark taken by `_try_lock`."""
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _LOCKED_AT, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def _count(fd: int) -> int:
    """Return the count of reads ended a mark holds; 0 before the first."""
    os.lseek(fd, _COUNT_AT, os.SEEK_SET)
    data = os.read(fd, _COUNT.size)
    return _COUNT.unpack(data)[0] if len(data) == _COUNT.size else 0


class ReadMark:
    """The mark of one process of the table's reads.

    Parameters
    ----------
    path : pathlib.Path
        Its file, made when missing.
    """

    def __init__(self, path: Path) -> None:
        self._fd = _open(path)

    @contextlib.contextmanager
    def held(self) -> Generator[None]:
        """Hold the mark while a read runs, and count the read as ended when it ends."""
        while not _try_lock(self._fd):
            time.sleep(_RETRY)
        try:
            yield
        finally:
            try:
                ended = _count(self._fd) + 1
                os.lseek(self._fd, _COUNT_AT, os.SEEK_SET)
                os.write(self._fd, _COUNT.pack(ended))
            finally:
                _unlock(self._fd)

    def close(self) -> None:
        """Close the file of the mark."""
        os.close(self._fd)


def marked(directory: Path) -> contextlib.AbstractContextManager[None]:
    """Hold this process's mark in `directory` while a read runs (`ReadMark.held`).

    Parameters
    ----------
    directory : pathlib.Path
        The directory of the marks the process of the copy looks at, made
        if missing. The mark is opened once, and kept for the next read.

    Returns
    -------
    contextlib.AbstractContextManager
        Holds the mark while the ``with`` block runs.
    """
    global _mark
    if _mark is None or _mark[0] != directory:
        if _mark is not None:
            _mark[1].close()
            _mark = None
        directory.mkdir(parents=True, exist_ok=True)
        _mark = (directory, ReadMark(directory / str(os.getpid())))
    return _mark[1].held()


class ReadWatch:
    """Looks at the marks of the reads in a directory, from the process of the copy.

    Parameters
    ----------
    directory : pathlib.Path
        The directory of the marks (it may not exist yet).
    """

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        # Each mark opened, and the count of reads ended it held at the last look.
        self._marks: dict[str, int] = {}
        self._counts: dict[str, int] = {}

    def look(self) -> tuple[bool, bool]:
        """Return whether a read runs now, and whether a read ended since the last look.

        A mark first seen with reads ended counts as a read ended: a read
        of a new process may have run whole between two looks.
        """
        running = ended = False
        names = [p.name for p in self._directory.iterdir()] if self._directory.is_dir() else []
        for name in names:
            fd = self._marks.get(name)
            if fd is None:
                with contextlib.suppress(OSError):
                    fd = self._marks[name] = _open(self._directory / name)
            if fd is None:
                continue
            if _try_lock(fd):
                _unlock(fd)
            else:
                running = True
            count = _count(fd)
            ended |= count != self._counts.get(name, 0)
            self._counts[name] = count
        return running, ended

    def close(self) -> None:
        """Close the marks opened."""
        for fd in self._marks.values():
            os.close(fd)
        self._marks.clear()
