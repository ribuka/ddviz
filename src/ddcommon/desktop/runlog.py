r"""Log file of the app and the marker that tells an abnormal end of the last run.

Both live in the app's directory, ``%LOCALAPPDATA%\<app>``: the app writes every
exception to ``logs\<log name>``, and places ``running`` while it runs. A
marker left by the last run means that run did not end normally, however it
ended (an exception, a kill, a crash inside WebView2 or pythonnet).
"""

from __future__ import annotations

import faulthandler
import logging
import os
import sys
import threading
from pathlib import Path
from typing import IO

_log = logging.getLogger(__name__)


def app_data_dir(app: str) -> Path:
    r"""Return the per-user directory of an app, ``%LOCALAPPDATA%\<app>``.

    Parameters
    ----------
    app : str
        Name of the app's directory.

    Returns
    -------
    pathlib.Path
        The directory, which may not exist. Without ``LOCALAPPDATA``, it is
        under ``~/.cache``.
    """
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".cache") / app


class RunLog:
    """The log file and the running marker of one run.

    Parameters
    ----------
    base : pathlib.Path
        Directory of the app (`app_data_dir`): the log goes in ``logs`` under
        it, and the marker is ``running`` in it.
    log_name : str
        File name of the log.
    keep : int or None
        How many ``*.log`` files of ``logs`` to keep, newest first and this
        run's own among them, once the log is open; None keeps all.
    marker : bool
        Whether to check and place the running marker. Without it, `start`
        returns False and `finish` does nothing.
    """

    def __init__(
        self, base: Path, log_name: str, *, keep: int | None, marker: bool
    ) -> None:
        self.path = base / "logs" / log_name
        self.marker = base / "running" if marker else None
        self._keep = keep
        self._file: IO[str] | None = None
        self._handler: logging.Handler | None = None

    def start(self) -> bool:
        """Open the log, route exceptions into it, and place the marker.

        Returns
        -------
        bool
            True when the last run left its marker, that is, ended abnormally;
            always False without the marker.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path, "a", encoding="utf-8")  # noqa: SIM115 - open for the whole run
        self._handler = logging.StreamHandler(self._file)
        self._handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root = logging.getLogger()
        root.addHandler(self._handler)
        root.setLevel(logging.INFO)
        # Native crashes (WebView2, pythonnet) never reach Python's handlers.
        faulthandler.enable(self._file)
        sys.excepthook = _log_exception
        threading.excepthook = _log_thread_exception
        if self._keep is not None:
            _remove_old_logs(self.path.parent, self._keep)
        if self.marker is None:
            _log.info("started, pid %d", os.getpid())
            return False
        crashed = self.marker.exists()
        if crashed:
            _log.warning("the last run did not end normally")
        self.marker.write_text(str(os.getpid()), encoding="utf-8")
        _log.info("started, pid %d", os.getpid())
        return crashed

    def finish(self) -> None:
        """Remove the marker: call only when the run ends normally."""
        if self.marker is None:
            return
        self.marker.unlink(missing_ok=True)
        _log.info("ended normally")

    def close(self) -> None:
        """Stop writing to the log file and close it."""
        if self._file is None:
            return
        faulthandler.disable()
        logging.getLogger().removeHandler(self._handler)
        self._file.close()
        self._file = None


def _remove_old_logs(folder: Path, keep: int) -> None:
    """Remove the ``*.log`` files of a folder but the `keep` newest.

    A file that cannot be removed (another process has it open) stays.
    """
    logs = sorted(folder.glob("*.log"), key=_modified, reverse=True)
    for path in logs[keep:]:
        try:
            path.unlink()
        except OSError:
            _log.info("kept an old log that cannot be removed: %s", path.name)


def _modified(path: Path) -> float:
    """Return when a file was last modified, or 0 when it is gone."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _log_exception(kind: type, value: BaseException, tb: object) -> None:
    """Log an uncaught exception of the main thread."""
    _log.critical("uncaught exception", exc_info=(kind, value, tb))


def _log_thread_exception(args: threading.ExceptHookArgs) -> None:
    """Log an uncaught exception of another thread."""
    _log.critical(
        "uncaught exception in thread %s",
        args.thread.name if args.thread else "?",
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )
