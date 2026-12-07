"""The Viewer's page as the server returns it: the opened path, and in the window its title and toolbar buttons."""

from __future__ import annotations

import html
from pathlib import Path

#: Where the template has the opened path, as text and in an attribute.
PATH_MARK = "__PATH__"


def index_page(template: Path, path: str, title: str | None) -> str:
    """Return the page with the opened path, marked for the window when `title` is given.

    Parameters
    ----------
    template : pathlib.Path
        ``static/index.html``.
    path : str
        The opened Parquet file or folder, shown in the toolbar.
    title : str or None
        The window's title (``ddviewer - <name>``) when the server serves the
        window: the page then carries ``<html class="desktop">``, which shows
        the toolbar's buttons (they call the window's JS API), and this
        title. None in a browser (``--port``): no buttons.

    Returns
    -------
    str
        The HTML.
    """
    page = template.read_text(encoding="utf-8").replace(PATH_MARK, html.escape(path))
    if title is None:
        return page
    page = page.replace('<html lang="en"', '<html lang="en" class="desktop"', 1)
    return page.replace("<title>ddviewer</title>", f"<title>{html.escape(title)}</title>", 1)
