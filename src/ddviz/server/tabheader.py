"""Which graph tab a request is for (docs/spec/ui-state.md, "グラフのタブ").

The window's page names the tab shown in the header `TAB_HEADER` of every
request that reads or replaces its results (`ddviz.server.results.TabResults`);
the large table of its table, which sends no header of the page's, names it
in the URL's query (``?tab=``) instead. A request that names none (the
browser's page, which has no tabs) is for the tab ``""``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Header, Request

# The header naming the tab (`static/js/tabrequest.js`'s `TAB_HEADER`).
TAB_HEADER = "X-Ddviz-Tab"

#: A route's parameter of the tab its request names in `TAB_HEADER`.
Tab = Annotated[str, Header(alias=TAB_HEADER)]


def request_tab(request: Request) -> str:
    """Return the tab a request names: in `TAB_HEADER`, or else in the URL's ``tab``; ``""`` for none."""
    return request.headers.get(TAB_HEADER) or request.query_params.get("tab", "")
