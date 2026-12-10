"""The Viewer's page as the server returns it: its title, and in the window the mark of the title bar's caption buttons."""

from __future__ import annotations

import html
from pathlib import Path

#: Where the template has the title, as text.
TITLE_MARK = "__TITLE__"


def index_page(template: Path, title: str, desktop: bool) -> str:
    """Return the page with its title, marked for the window when `desktop`.

    Parameters
    ----------
    template : pathlib.Path
        ``static/index.html``.
    title : str
        The title (``ddviewer - <the opened path>``): the page's and the
        title bar's, which shortens it to fit (``static/app_menu.js``).
    desktop : bool
        Whether the server serves the window: the page then carries
        ``<html class="desktop">``, which leaves room for the caption
        buttons and shows the menu's items that call the window's JS API. A
        browser (``--port``) gets neither.

    Returns
    -------
    str
        The HTML.
    """
    page = template.read_text(encoding="utf-8").replace(TITLE_MARK, html.escape(title))
    if not desktop:
        return page
    return page.replace('<html lang="en"', '<html lang="en" class="desktop"', 1)
