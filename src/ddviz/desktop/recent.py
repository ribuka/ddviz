r"""The list of what was opened recently: inputs and files of the drawing settings (``%LOCALAPPDATA%\ddviz\recent.json``).

The app menu's `File → Open Recent` and the chooser's list show it
(`docs/spec/ui-state.md`, "最近開いたもの"). One file per Windows user:
the window is one per Windows session (`ddviz.desktop.single_instance`), so
one process alone writes it. A file missing or broken reads as an empty list,
and the next write replaces it with a good one.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

_log = logging.getLogger(__name__)

#: The ``format`` of the file.
FORMAT = "ddviz-recent"
#: The ``version`` of the file this reads and writes.
VERSION = 1
#: The kinds of an item: Parquet files, a folder, a file of the drawing settings.
KINDS = ("files", "folder", "draw")

#: An item's identity: its kind, its paths in order as compared, and whether
#: a folder's subfolders are read.
type _Key = tuple[str, tuple[str, ...], bool]


def _key(kind: str, paths: list[str], recursive: bool) -> _Key:
    """Return the identity of an item: paths compared as Windows does (`os.path.normcase`)."""
    return kind, tuple(os.path.normcase(p) for p in paths), recursive


def _now() -> dt.datetime:
    """Return the local time with its time zone, to the second."""
    return dt.datetime.now().astimezone().replace(microsecond=0)


def _entry_shaped(entry: object) -> bool:
    """Return whether `entry` is an item of the file."""
    if not isinstance(entry, dict) or set(entry) != {"kind", "paths", "recursive", "opened_at", "missing"}:
        return False
    paths = entry["paths"]
    if entry["kind"] not in KINDS or not isinstance(paths, list) or not paths:
        return False
    if not all(isinstance(p, str) and p for p in paths):
        return False
    if not isinstance(entry["recursive"], bool) or not isinstance(entry["missing"], bool):
        return False
    try:
        opened = dt.datetime.fromisoformat(entry["opened_at"])
    except (TypeError, ValueError):
        return False
    return opened.tzinfo is not None


def _parse(text: str) -> tuple[bool, list[dict]]:
    """Return ``last_recursive`` and the items of the file's text.

    Raises
    ------
    ValueError
        When it is not JSON, or not the file of this `FORMAT` and `VERSION`
        in its shape.
    """
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != VERSION:
        raise ValueError("not a ddviz-recent file of version 1")
    last, entries = data.get("last_recursive"), data.get("entries")
    shaped = isinstance(entries, list) and all(_entry_shaped(e) for e in entries)
    if not isinstance(last, bool) or not shaped:
        raise ValueError("last_recursive or an entry has a wrong shape")
    return last, entries


class RecentFiles:
    """Reads and writes the list of what was opened recently, newest first.

    Parameters
    ----------
    path : pathlib.Path
        The file (``recent.json`` in `ddviz.desktop.appdir.app_dir`).
    limits : callable
        Returns the most items kept and the days an item is kept after it
        was last opened (``recent.max_entries`` and ``recent.max_days``);
        called once per call that reads or writes, so a change in the
        Preferences takes effect from the next one.
    clock : callable, optional
        Returns the local time with its time zone, to the second.
    """

    def __init__(
        self, path: Path, limits: Callable[[], tuple[int, int]], clock: Callable[[], dt.datetime] = _now
    ) -> None:
        self.path = path
        self._limits = limits
        self._clock = clock
        # Calls come from pywebview's threads, one per call.
        self._lock = threading.Lock()

    def entries(self) -> list[dict]:
        """Return the items, newest first, without those past the limits.

        Returns
        -------
        list of dict
            ``{"kind", "paths", "recursive", "opened_at", "missing"}`` of each
            item, as the file has them.
        """
        with self._lock:
            return self._kept(self._read()[1])

    def last_recursive(self) -> bool:
        """Return whether `Open folder…` read the subfolders the last time it opened a folder."""
        with self._lock:
            return self._read()[0]

    def set_last_recursive(self, recursive: bool) -> None:
        """Write whether `Open folder…` read the subfolders of the folder it opened now."""
        with self._lock:
            _, entries = self._read()
            self._write(recursive, self._kept(entries))

    def add(self, kind: str, paths: list[str], recursive: bool) -> None:
        """Put an item first, opened now and found: the same item moves there instead of being listed twice.

        Parameters
        ----------
        kind : str
            One of `KINDS`.
        paths : list of str
            Absolute paths: the Parquet files, the folder, or the file of the
            drawing settings.
        recursive : bool
            For a folder, whether its subfolders are read; False otherwise.
        """
        key = _key(kind, paths, recursive)
        entry = {
            "kind": kind,
            "paths": list(paths),
            "recursive": recursive,
            "opened_at": self._clock().isoformat(timespec="seconds"),
            "missing": False,
        }
        with self._lock:
            last, entries = self._read()
            others = [e for e in entries if _key(e["kind"], e["paths"], e["recursive"]) != key]
            self._write(last, self._kept([entry, *others]))

    def mark_missing(self, kind: str, paths: list[str], recursive: bool) -> None:
        """Mark the item as not found where it was looked for; it keeps its place and time."""
        key = _key(kind, paths, recursive)
        with self._lock:
            last, entries = self._read()
            for entry in entries:
                if _key(entry["kind"], entry["paths"], entry["recursive"]) == key:
                    entry["missing"] = True
            self._write(last, self._kept(entries))

    def clear(self) -> None:
        """Remove every item; ``last_recursive`` stays."""
        with self._lock:
            self._write(self._read()[0], [])

    def _kept(self, entries: list[dict]) -> list[dict]:
        """Return `entries` without those opened more than ``max_days`` ago and past the first ``max_entries``."""
        max_entries, max_days = self._limits()
        oldest = self._clock() - dt.timedelta(days=max_days)
        fresh = [e for e in entries if dt.datetime.fromisoformat(e["opened_at"]) >= oldest]
        return fresh[:max_entries]

    def _read(self) -> tuple[bool, list[dict]]:
        """Return ``last_recursive`` and the items of the file; False and none when it is missing or broken."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return False, []
        except (OSError, UnicodeDecodeError) as error:
            _log.warning("cannot read %s: %s", self.path, error)
            return False, []
        try:
            return _parse(text)
        except ValueError as error:  # json.JSONDecodeError is a ValueError
            _log.warning("ignoring the broken %s: %s", self.path, error)
            return False, []

    def _write(self, last_recursive: bool, entries: list[dict]) -> None:
        """Replace the file with one of `entries`, through a temporary file in its folder; a failure is logged."""
        data = {"format": FORMAT, "version": VERSION, "last_recursive": last_recursive, "entries": entries}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.path.parent, prefix=".recent-", suffix=".tmp", delete=False
            ) as file:
                json.dump(data, file, ensure_ascii=False, indent=1)
            try:
                os.replace(file.name, self.path)
            except OSError:
                Path(file.name).unlink(missing_ok=True)
                raise
        except OSError as error:
            _log.warning("cannot write %s: %s", self.path, error)
