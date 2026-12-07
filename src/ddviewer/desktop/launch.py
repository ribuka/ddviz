"""The processes the Viewer starts: another Viewer for a dataset, and ddviz for the opened one.

Both start with ``subprocess.Popen`` and are not waited for. In the exe they
get ``PYINSTALLER_RESET_ENVIRONMENT=1``, which makes PyInstaller's bootloader
start them as an app of their own rather than as a part of this one (its
splash screen and its folders).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

#: ddviz's exe, which sits next to the Viewer's in the same folder.
DDVIZ_EXE = "ddviz.exe"
_RESET = {"PYINSTALLER_RESET_ENVIRONMENT": "1"}


def _frozen() -> bool:
    """Return whether this runs as the exe."""
    return bool(getattr(sys, "frozen", False))


def viewer_command(path: str) -> list[str]:
    """Return the command that opens a dataset in a new Viewer.

    Parameters
    ----------
    path : str
        The Parquet file or folder.

    Returns
    -------
    list of str
        ``[sys.executable, path]`` in the exe (PyInstaller's
        ``sys.executable`` is the exe), ``[sys.executable, "-m", "ddviewer",
        path]`` in development.
    """
    if _frozen():
        return [sys.executable, path]
    return [sys.executable, "-m", "ddviewer", path]


def ddviz_command(path: str, folder: bool) -> list[str]:
    """Return the command that opens a dataset in ddviz.

    Parameters
    ----------
    path : str
        The Parquet file or folder.
    folder : bool
        Whether `path` is a folder: ddviz then reads its subfolders too
        (``--recursive``), as the Viewer does.

    Returns
    -------
    list of str
        ``[<ddviz.exe next to this exe>, path]`` in the exe,
        ``[sys.executable, "-m", "ddviz", path]`` in development, with
        ``"--recursive"`` at the end for a folder.
    """
    if _frozen():
        command = [str(Path(sys.executable).with_name(DDVIZ_EXE)), path]
    else:
        command = [sys.executable, "-m", "ddviz", path]
    return [*command, "--recursive"] if folder else command


def ddviz_missing_message(exe: str) -> str:
    """Return the message shown when ddviz's exe is not next to the Viewer's.

    Parameters
    ----------
    exe : str
        Where ddviz's exe was looked for.

    Returns
    -------
    str
        The text of the message box.
    """
    return f'{DDVIZ_EXE} was not found next to ddviewer.exe: "{exe}"'


def _start(command: list[str]) -> None:
    """Start a process without waiting for it."""
    env = {**os.environ, **_RESET} if _frozen() else None
    subprocess.Popen(command, env=env)


def open_viewer(path: str) -> None:
    """Open a dataset in a new Viewer process; it checks the path itself.

    Parameters
    ----------
    path : str
        The Parquet file or folder.
    """
    _start(viewer_command(path))


def open_in_ddviz(path: str, warn: Callable[[str], None]) -> None:
    """Open a dataset in ddviz, in a new process; in the exe without ddviz's exe, tell it instead.

    A ddviz already running keeps to its limit on concurrent use: it comes
    to the front and does not open the path.

    Parameters
    ----------
    path : str
        The Parquet file or folder the Viewer shows.
    warn : callable
        Shows a message box (`ddviewer.desktop.appdir.show_warning`).
    """
    command = ddviz_command(path, Path(path).is_dir())
    if _frozen() and not Path(command[0]).is_file():
        warn(ddviz_missing_message(command[0]))
        return
    _start(command)
