"""The static files both apps' pages share (``ddcommon/static``): the title bar's row and its menus.

Each app's UI server serves them at `URL` (`mount_common`); the windows'
own pages, which no server serves, embed them
(`ddcommon.desktop.titlebar.embedded_style`, `embedded_script`).
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

#: The shared static files.
STATIC = Path(__file__).parents[1] / "static"
#: Where the UI servers serve them.
URL = "/common"


def mount_common(app: FastAPI) -> None:
    """Serve the shared static files at `URL`.

    Parameters
    ----------
    app : fastapi.FastAPI
        The UI server's app.
    """
    app.mount(URL, StaticFiles(directory=STATIC), name="common")
