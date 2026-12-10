"""E2E: the Viewer's screens follow the OS's color scheme: dark surfaces with readable text in dark, the colors of before in light (Issue #575); the title bar's row and its menus too (Issue #577)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from ddviewer.desktop.window import loading_page, start_page
from tests.e2e.conftest import pick_column, viewer_opened

pytestmark = pytest.mark.e2e

Rgb = tuple[int, int, int]

# The color of an element's text, and the background it is drawn on: the
# first ancestor's (itself included) that is not transparent.
COLORS = """(element) => {
  const rgb = (text) => text.match(/[\\d.]+/g).slice(0, 3).map(Number);
  const alpha = (text) => { const parts = text.match(/[\\d.]+/g); return parts.length > 3 ? Number(parts[3]) : 1; };
  let shown = element;
  while (shown && alpha(getComputedStyle(shown).backgroundColor) === 0) shown = shown.parentElement;
  const background = shown ? getComputedStyle(shown).backgroundColor : "rgb(255, 255, 255)";
  return { background: rgb(background), text: rgb(getComputedStyle(element).color) };
}"""

WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
# The light colors of before Issue #575, and the title bar's row of ddviz
# (#f3f3f3) that Issue #577 gave the Viewer.
LIGHT = {
    "page": (WHITE, BLACK),
    "title bar": ((243, 243, 243), BLACK),
    "… menu": (WHITE, BLACK),
    "column menu": (WHITE, BLACK),
    "Join…": (WHITE, BLACK),
    "column list": (WHITE, BLACK),
    "Flag duplicates…": (WHITE, BLACK),
    "notice": ((254, 247, 224), BLACK),
}


def _luminance(rgb: Rgb) -> float:
    """Return the relative luminance of an sRGB color (WCAG 2)."""
    linear = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: Rgb, b: Rgb) -> float:
    """Return the contrast ratio of two colors (WCAG 2)."""
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _colors(locator: Locator) -> tuple[Rgb, Rgb]:
    """Return the background `locator`'s text is drawn on, and the text's color."""
    colors = locator.evaluate(COLORS)
    return tuple(colors["background"]), tuple(colors["text"])


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 4 rows: ``key`` 0, 0, 1, 2 and ``n`` 0 to 3."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({"key": [0, 0, 1, 2], "n": [0, 1, 2, 3]}).write_parquet(path)
    with viewer_opened(page, path, tmp_path) as opened:
        yield opened


def _surfaces(page: Page) -> tuple[dict[str, tuple[Rgb, Rgb]], dict[str, Rgb]]:
    """Go through the table's screens and return each surface's background and text, and the backgrounds of standard controls.

    The surfaces: the page, the title bar's row, its `…` menu, the dialogs
    of Join… and Flag duplicates…, the list of a column field, the message
    above the table once a flag of duplicates is made, and the right-click
    menu of the column it added.
    """
    surfaces = {}
    controls = {}
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    surfaces["page"] = _colors(page.locator("body"))
    surfaces["title bar"] = _colors(page.locator(".titlebar-title"))
    menu = page.get_by_role("button", name="Menu", exact=True)

    menu.click()
    surfaces["… menu"] = _colors(page.get_by_role("menuitem", name="Join…"))
    page.get_by_role("menuitem", name="Join…").click()
    join = page.locator(".viewer-join-dialog")
    expect(join).to_be_visible()
    surfaces["Join…"] = _colors(join.locator("h2"))
    controls["text field"] = _colors(join.locator("[data-field='path']"))[0]
    controls["button"] = _colors(join.get_by_role("button", name="Cancel"))[0]
    join.locator("[data-field='column']").first.focus()
    option = page.locator(".viewer-column-list:popover-open [role='option']", has_text="key")
    expect(option).to_be_visible()
    # The option's own background is the hovered or selected one; the list's is its surface.
    surfaces["column list"] = (_colors(page.locator(".viewer-column-list:popover-open"))[0], _colors(option)[1])
    page.keyboard.press("Escape")
    join.get_by_role("button", name="Cancel").click()
    expect(join).to_be_hidden()

    menu.click()
    page.get_by_role("menuitem", name="Flag duplicates…").click()
    duplicates = page.locator(".viewer-duplicate-dialog")
    expect(duplicates).to_be_visible()
    surfaces["Flag duplicates…"] = _colors(duplicates.locator("h2"))
    pick_column(page, 0, "key")
    duplicates.get_by_role("button", name="Create").click()
    expect(duplicates).to_be_hidden()
    expect(page.locator("#notice")).to_be_visible()
    surfaces["notice"] = _colors(page.locator(".viewer-notice-text"))
    page.locator(".dt-large-colhead[title='duplicated']").click(button="right")
    surfaces["column menu"] = _colors(page.get_by_role("menuitem", name="Remove"))
    page.keyboard.press("Escape")
    return surfaces, controls


def test_in_dark_every_surface_is_dark_and_its_text_readable(viewer_page: Page) -> None:
    """With the OS in dark, each surface's luminance is 0.1 or less with a contrast of 4.5 or more to its text; standard fields and buttons 0.2 or less."""
    viewer_page.emulate_media(color_scheme="dark")
    surfaces, controls = _surfaces(viewer_page)
    for name, (background, text) in surfaces.items():
        assert _luminance(background) <= 0.1, (name, background)
        assert _contrast(background, text) >= 4.5, (name, background, text)
    for name, background in controls.items():
        assert _luminance(background) <= 0.2, (name, background)


def test_in_light_the_surfaces_keep_their_colors(viewer_page: Page) -> None:
    """With the OS in light, the page, the menu, the dialogs and the list are white with black text and the message is #fef7e0, as before Issue #575."""
    viewer_page.emulate_media(color_scheme="light")
    surfaces, _ = _surfaces(viewer_page)
    assert {name: surfaces[name] for name in LIGHT} == LIGHT


@pytest.mark.parametrize("html", [start_page, loading_page], ids=["start", "loading"])
def test_the_screens_without_a_server_follow_the_scheme(page: Page, html: Callable[[], str]) -> None:
    """The start and the loading screens and their title bar's row are dark with readable text in dark; in light the screens are white with black text and the row #f3f3f3."""
    page.set_content(html())
    page.emulate_media(color_scheme="dark")
    for part in ("main", ".titlebar-title"):
        background, text = _colors(page.locator(part))
        assert _luminance(background) <= 0.1, part
        assert _contrast(background, text) >= 4.5, part
    page.emulate_media(color_scheme="light")
    assert _colors(page.locator("main")) == (WHITE, BLACK)
    assert _colors(page.locator(".titlebar-title")) == LIGHT["title bar"]


def test_the_start_screen_buttons_and_menu_are_dark_in_dark(page: Page) -> None:
    """The start screen's standard buttons follow the OS too, and so does its `…` menu."""
    page.set_content(start_page())
    page.emulate_media(color_scheme="dark")
    background, _ = _colors(page.locator("main").get_by_role("button", name="Open file…"))
    assert _luminance(background) <= 0.2
    page.get_by_role("button", name="Menu", exact=True).click()
    background, text = _colors(page.get_by_role("menuitem", name="Open file…"))
    assert _luminance(background) <= 0.1
    assert _contrast(background, text) >= 4.5
