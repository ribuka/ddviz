"""JS: converting.js writes the overlay shown while columns are converted, compared or joined, whose box keeps its size whatever the text (Issue #751)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

INDEX = Path(__file__).parents[2] / "src" / "ddviz" / "static" / "index.html"
LONG = "c" * 200

# Puts the app's overlay, shown, on the page with the app's styles, and
# keeps the module as `window.converting`.
SETUP = """async (html) => {
  window.converting = await import("/static/js/converting.js");
  const markup = new DOMParser().parseFromString(html, "text/html");
  const root = document.importNode(markup.getElementById("converting"), true);
  root.hidden = false;
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/static/app.css";
  const loaded = new Promise((resolve) => style.addEventListener("load", resolve));
  document.head.append(style);
  document.body.append(root);
  await loaded;
}"""

# Writes each of `shown` into the overlay (a progress `{done, total, column}`
# with the conversion's first line, or `"joining"`), and returns, for each,
# the box's size, the lines' text and title, whether the column's line is
# cut, and the bar's `max` and `value` attribute.
SHOW = """(shown) => {
  const { convertingText, showJoining, showProgress } = window.converting;
  const root = document.getElementById("converting");
  const column = document.getElementById("converting-column");
  const bar = document.getElementById("converting-bar");
  return shown.map((message) => {
    if (message === "joining") showJoining(root);
    else showProgress(root, message, convertingText(message));
    const box = root.querySelector(".box").getBoundingClientRect();
    return {
      size: [box.width, box.height],
      text: document.getElementById("converting-text").textContent,
      column: column.textContent,
      title: column.getAttribute("title"),
      cut: column.scrollWidth > column.clientWidth,
      max: bar.max,
      value: bar.getAttribute("value"),
    };
  });
}"""


@pytest.fixture
def overlay(js_page: Page) -> Iterator[Page]:
    """Return the shared page with the app's overlay on it, shown; remove the overlay and the styles after the test."""
    js_page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    yield js_page
    js_page.evaluate(
        """() => {
          document.getElementById("converting").remove();
          document.querySelector('link[href="/static/app.css"]').remove();
          delete window.converting;
        }"""
    )


def test_the_box_keeps_its_size_for_a_short_name_a_long_name_joining_and_more_digits(
    overlay: Page,
) -> None:
    """The box is as wide and as high for `a`, a name of 200 characters, `Joining…`, and `9 / 40` and `10 / 40`."""
    shown = overlay.evaluate(
        SHOW,
        [
            {"done": 2, "total": 40, "column": "a"},
            {"done": 2, "total": 40, "column": LONG},
            "joining",
            {"done": 8, "total": 40, "column": "a"},
            {"done": 9, "total": 40, "column": "a"},
        ],
    )

    assert [item["size"] for item in shown] == [shown[0]["size"]] * 5
    assert [item["text"] for item in shown] == [
        "Converting columns on first use (3 / 40)",
        "Converting columns on first use (3 / 40)",
        "Joining…",
        "Converting columns on first use (9 / 40)",
        "Converting columns on first use (10 / 40)",
    ]


def test_a_long_name_is_cut_and_whole_in_the_title(overlay: Page) -> None:
    """A name of 200 characters overflows the column's line, which keeps the whole name in its title; a short one does not."""
    short, long = overlay.evaluate(
        SHOW,
        [
            {"done": 0, "total": 2, "column": "a"},
            {"done": 1, "total": 2, "column": LONG},
        ],
    )

    assert (short["column"], short["title"], short["cut"]) == ("a", "a", False)
    assert (long["column"], long["title"], long["cut"]) == (LONG, LONG, True)


def test_the_bar_shows_the_progress_and_no_value_while_joining(overlay: Page) -> None:
    """A progress sets the bar's `max` to `total` and its value to `done`; `Joining…` takes the value away, and the column with its title."""
    progress, joining = overlay.evaluate(
        SHOW, [{"done": 3, "total": 7, "column": "temp"}, "joining"]
    )

    assert (progress["max"], progress["value"]) == (7, "3")
    assert (joining["column"], joining["title"], joining["value"]) == ("", None, None)


def test_the_box_stays_in_the_narrowest_window(overlay: Page) -> None:
    """In the narrowest window of the E2E tests (360 x 420, `test_narrow_window.py`), the box with a name of 200 characters stays inside it."""
    size = overlay.viewport_size
    assert size is not None
    overlay.set_viewport_size({"width": 360, "height": 420})
    try:
        overlay.evaluate(SHOW, [{"done": 0, "total": 1, "column": LONG}])
        box = overlay.locator("#converting .box").bounding_box()
    finally:
        overlay.set_viewport_size(size)

    assert box["x"] >= 0
    assert box["x"] + box["width"] <= 360
