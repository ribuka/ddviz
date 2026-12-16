"""JS: columns.js jumps the table to a clicked column only while it can, with a pointer and a title that say so (Issue #509); it marks a flag column with the flag icon and asks for the columns with values only while all-null columns are hidden (Issue #676)."""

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

# A flag column, a column a join added and a column transformed, with the
# definitions and expressions the answer gives them.
ADDED = [
    {**_column("mine", 10), "flag": True},
    {**_column("picked", 10), "flag": True},
    {**_column("joined", 10), "joined": True},
    _column("scaled", 10),
]
FLAGS = {
    "mine": {"kind": "label", "column": "label", "labels": ["mine"]},
    "picked": {"kind": "selection", "labels": ["a"]},
}
TRANSFORMS = {"scaled": 'pl.col("scaled") * 2'}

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


def serve_columns(page: Page, listed: list[dict], flags: dict, transforms: dict) -> list[dict]:
    """Answer `GET /api/columns` with the columns of `listed` whose names hold the keyword, and return the list the queries asked go into."""
    queries: list[dict] = []

    def columns(route: Route) -> None:
        query = parse_qs(urlparse(route.request.url).query)
        queries.append(query)
        keyword = query.get("q", [""])[0]
        found = [c for c in listed if keyword in c["name"]]
        body = {
            "total": len(listed),
            "matched": len(found),
            "rows": 10,
            "columns": found,
            "shares": "done",
            "flags": flags,
            "transforms": transforms,
        }
        route.fulfill(body=json.dumps(body), content_type="application/json")

    page.route("**/api/columns?*", columns)
    return queries


@pytest.fixture
def list_page(clock_page: Page) -> Page:
    """Return a page of its own with the column list of `SETUP`.

    `GET /api/columns` answers the columns of `COLUMNS` whose names hold the
    keyword.
    """
    serve_columns(clock_page, COLUMNS, {}, {})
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


# The marks right of each listed column's name: class, text, title and the
# `d` of the paths of its icon.
MARKS = """() => [...document.querySelectorAll(".column-list .column")].map((item) =>
  [...item.querySelectorAll(".joined, .flag, .transformed")].map((mark) => ({
    kind: mark.className,
    text: mark.textContent,
    title: mark.title,
    paths: [...mark.querySelectorAll("svg path")].map((p) => p.getAttribute("d")),
    svgs: mark.querySelectorAll("svg").length,
  })))"""


def test_a_flag_column_has_the_flag_icon_of_the_tab_and_the_others_keep_their_letters(clock_page: Page) -> None:
    """A flag column's mark is the flag icon of the tab of the added columns (no text, one `svg` of the same path), titled by its condition; J and T stay letters."""
    page = clock_page
    serve_columns(page, ADDED, FLAGS, TRANSFORMS)
    page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    tab = page.evaluate(
        """() => [...document.querySelectorAll('[data-kind="added"] svg path')].map((p) => p.getAttribute("d"))"""
    )
    assert len(tab) == 1
    flag = {"kind": "flag", "text": "", "paths": tab, "svgs": 1}
    assert page.evaluate(MARKS) == [
        [{**flag, "title": "Flag: label mine"}],
        [{**flag, "title": "Selection (1 step)"}],
        [{"kind": "joined", "text": "J", "title": "Joined: ", "paths": [], "svgs": 0}],
        [{"kind": "transformed", "text": "T", "title": 'Transform: pl.col("scaled") * 2', "paths": [], "svgs": 0}],
    ]


def test_hiding_the_all_null_columns_asks_for_a_share_of_zero(clock_page: Page) -> None:
    """Ticked, Hide all-null columns asks `/api/columns` with `min_share=0`; unticked, without `min_share`."""
    page = clock_page
    queries = serve_columns(page, COLUMNS, {}, {})
    page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    for ticked in (True, False):
        before = len(queries)
        page.evaluate(
            """(ticked) => {
              const box = document.querySelector(".column-hide-empty");
              box.checked = ticked;
              box.dispatchEvent(new Event("change"));
            }""",
            ticked,
        )
        page.evaluate("() => list.refresh()")
        asked = queries[before:]
        assert asked, ticked
        assert all(q.get("min_share") == (["0"] if ticked else None) for q in asked), asked
    assert queries[0].get("min_share") is None


# The count above the list, in a list 240px wide (the left pane): its text,
# title, height, and whether its text is longer than the box.
COUNT = """() => {
  document.getElementById("columns").style.width = "240px";
  const count = document.querySelector(".column-count");
  return {
    text: count.textContent,
    title: count.title,
    height: count.getBoundingClientRect().height,
    cut: count.scrollWidth > count.clientWidth,
  };
}"""


def test_the_count_keeps_one_line_whatever_its_text(clock_page: Page) -> None:
    """The count above the list has the same height with its rows counted, still counted, with only the first columns shown, and with an error; a text cut short is whole in its title (Issue #758).

    When the note of the rows still counted wrapped, the list moved up under
    a pressed column when they came, and the column below it was dragged.
    """
    page = clock_page
    answer: dict = {}

    def columns(route: Route) -> None:
        if "error" in answer:
            route.fulfill(status=500, body=answer["error"])
            return
        body = {
            "total": answer["total"],
            "matched": answer["matched"],
            "rows": 10,
            "columns": COLUMNS,
            "shares": answer["shares"],
            "flags": {},
            "transforms": {},
        }
        route.fulfill(body=json.dumps(body), content_type="application/json")

    page.route("**/api/columns?*", columns)
    answer.update(total=2, matched=2, shares="done")
    page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    done = page.evaluate(COUNT)
    assert done == {"text": "2 of 2 columns", "title": "2 of 2 columns", "height": done["height"], "cut": False}
    cases = [
        ({"total": 100000, "matched": 2, "shares": "pending"}, "2 of 100,000 columns (counting non-null rows)"),
        (
            {"total": 100000, "matched": 25000, "shares": "pending"},
            "25,000 of 100,000 columns, showing the first 2 (counting non-null rows)",
        ),
        ({"total": 100000, "matched": 25000, "shares": "done"}, "25,000 of 100,000 columns, showing the first 2"),
        (
            {"error": "the file could not be read: it was moved or deleted while open"},
            "Error: the file could not be read: it was moved or deleted while open",
        ),
    ]
    for given, text in cases:
        answer.clear()
        answer.update(given)
        # The list throws on an error: the count shows it.
        page.evaluate("() => list.refresh().catch(() => {})")
        shown = page.evaluate(COUNT)
        assert shown == {"text": text, "title": text, "height": done["height"], "cut": True}, given
