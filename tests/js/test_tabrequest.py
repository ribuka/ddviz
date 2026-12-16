"""JS: tabrequest.js names the graph tab shown in the requests of its results (Issue #765)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Calls tabrequest.js with the tab `id` set, returns what `body` (over the
# module `m`) returns, and sets no tab again: the module's state is the
# shared page's.
CALL = """async ([id, body]) => {
  const m = await import("/static/js/tabrequest.js");
  m.setRequestTab(id);
  try {
    return new Function("m", body)(m);
  } finally {
    m.setRequestTab(null);
  }
}"""


def _call(page: Page, tab: object, body: str) -> object:
    """Return what `body` returns with the tab `tab` set."""
    return page.evaluate(CALL, [tab, body])


def test_without_a_tab_the_requests_name_none(js_page: Page) -> None:
    """The browser's page sets no tab: the headers stay as given, and the URL and the parameters have no tab."""
    result = _call(
        js_page,
        None,
        'return [m.tabHeaders({ "Content-Type": "a" }), m.tabHeaders(), m.tabParams(), m.tabUrl("/api/x?a=1")];',
    )
    assert result == [{"Content-Type": "a"}, {}, {}, "/api/x?a=1"]


def test_a_tab_goes_in_the_header_and_the_query(js_page: Page) -> None:
    """With tab 3 shown, the header names it beside the others, and the URL's query too, after a query or alone."""
    result = _call(
        js_page,
        3,
        'return [m.tabHeaders({ "Content-Type": "a" }), m.tabParams(), m.tabUrl("/api/x?a=1"), m.tabUrl("/api/x")];',
    )
    assert result == [{"Content-Type": "a", "X-Ddviz-Tab": "3"}, {"tab": "3"}, "/api/x?a=1&tab=3", "/api/x?tab=3"]
