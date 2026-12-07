r"""The app's name, its per-user directory and its message box.

The name is in one place: the directory ``%LOCALAPPDATA%\ddviz`` (the run
log, the window's record and WebView2's data) and the title of the message
box use it. The server's own values (the cookie, the workers' module) are in
`ddviz.server`, which does not import `desktop`.
"""

from __future__ import annotations

from pathlib import Path

from ddcommon.desktop import messages
from ddcommon.desktop.runlog import app_data_dir

APP_NAME = "ddviz"


def app_dir() -> Path:
    r"""Return the app's per-user directory, ``%LOCALAPPDATA%\ddviz``.

    Returns
    -------
    pathlib.Path
        The directory, which may not exist.
    """
    return app_data_dir(APP_NAME)


def show_warning(text: str) -> None:
    """Show a modal message box titled with the app's name; off Windows, only log the text.

    Parameters
    ----------
    text : str
        The message.
    """
    messages.show_warning(text, APP_NAME)
