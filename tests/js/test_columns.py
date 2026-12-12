"""JS: columns.js jumps the table to a clicked column only while it can, with a pointer and a title that say so (Issue #509)."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Page, Route

pytestmark = pytest.mark.js

INDEX = Path(__file__).parents[2] / "src" / "ddviz" / "static" / "index.html"
HINT = "Click to go to this column in the table"


def _column(name: str, nonnull: int) -> dict:
    """Return a numeric column of the answer of `GET /api/columns`, of 10 rows."""
    return {
        "name": name,
        "dtype": "Float64",
        "numeric": True,
        "temporal": False,
        "joined": False,
        "flag": False,
        "nonnull": nonnull,
        "share": nonnull / 10,
    }


COLUMNS = [_column("alpha", 7), _column("beta", 10)]

# Makes the column list from the app's markup and styles, with `onJump`
# recording into `window.jumps`, and keeps it as `window.list`.
SETUP = """async (html) => {
  const { attachColumnList } = await import("/static/js/columns.js");
  const markup = new DOMParser().parseFromString(html, "text/html");
  const root = document.importNode(markup.getElementById("columns"), true);
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/static/app.css";
  const loaded = new Promise((resolve) => style.addEventListener("load", resolve));
  document.head.append(style);
  document.body.append(root);
  await loaded;
  window.jumps = [];
  window.list = attachColumnList(root, () => {}, () => "", (name) => window.jumps.push(name));
  await window.list.loaded;
}"""

# Clicks every listed item, and returns the names jumped to by the clicks
# and, per item, its title and cursor.
CLICK = """() => {
  window.jumps = [];
  const items = [...document.querySelectorAll(".column-list .column")];
  for (const item of items) item.click();
  return {
    jumps: window.jumps,
    items: items.map((item) => ({ title: item.title, cursor: getComputedStyle(item).cursor })),
  };
}"""


@pytest.fixture
def list_page(clock_page: Page) -> Page:
    """Return a page of its own with the column list of `SETUP`.

    `GET /api/columns` answers the columns of `COLUMNS` whose names hold the
    keyword.
    """

    def columns(route: Route) -> None:
        keyword = parse_qs(urlparse(route.request.url).query).get("q", [""])[0]
        found = [c for c in COLUMNS if keyword in c["name"]]
        body = {
            "total": len(COLUMNS),
            "matched": len(found),
            "rows": 10,
            "columns": found,
            "shares": "done",
            "flags": {},
        }
        route.fulfill(body=json.dumps(body), content_type="application/json")

    clock_page.route("**/api/columns?*", columns)
    clock_page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    return clock_page


def test_a_click_jumps_only_while_the_list_is_jumpable(list_page: Page) -> None:
    """Off, a click jumps nowhere and the item keeps its title and grab cursor; on, it jumps to that column, with a pointer and the hint on a line of its own."""
    alpha = "alpha (Float64, 7 non-null rows)"
    beta = "beta (Float64, 10 non-null rows)"
    off = {"jumps": [], "items": [{"title": alpha, "cursor": "grab"}, {"title": beta, "cursor": "grab"}]}
    assert list_page.evaluate(CLICK) == off
    list_page.evaluate("() => list.setJumpable(true)")
    assert list_page.evaluate(CLICK) == {
        "jumps": ["alpha", "beta"],
        "items": [
            {"title": f"{alpha}\n{HINT}", "cursor": "pointer"},
            {"title": f"{beta}\n{HINT}", "cursor": "pointer"},
        ],
    }
    list_page.evaluate("() => list.setJumpable(false)")
    assert list_page.evaluate(CLICK) == off


def test_items_a_search_makes_take_the_hint(list_page: Page) -> None:
    """The items a later search lists anew carry the hint while the list is jumpable, and lose it when it is not."""
    list_page.evaluate("() => list.setJumpable(true)")
    list_page.evaluate(
        """async () => {
          document.querySelector(".column-search").value = "be";
          await list.refresh();
        }"""
    )
    beta = "beta (Float64, 10 non-null rows)"
    assert list_page.evaluate(CLICK) == {
        "jumps": ["beta"],
        "items": [{"title": f"{beta}\n{HINT}", "cursor": "pointer"}],
    }
    list_page.evaluate("() => list.setJumpable(false)")
    assert list_page.evaluate(CLICK)["items"] == [{"title": beta, "cursor": "grab"}]
