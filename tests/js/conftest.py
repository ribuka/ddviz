"""JS fixtures: a blank page whose `/static/` serves `src/ddviz/static` without the app, `/static/large/` the large table's files (`awesome_datatable_large.STATIC_DIR`) and `/common/` the shared files (`src/ddcommon/static`), as the app does; and a blank page of the Viewer's own origin.

A test calls a module's functions with
`page.evaluate("async (args) => { const m = await import('/static/js/<file>.js'); ... }", args)`.
A test that makes elements makes them itself and removes them at its end.
After each test that uses `js_page`, `window.fetch` goes back to the page's own.

The Viewer's page (`viewer_js_page`) is on another origin, as its modules
import with absolute paths of the Viewer's server: `/static/` serves
`src/ddviewer/static`, `/large/` the large table's files and `/common/` the
shared files. Each test gets
a page of its own.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from awesome_datatable_large import STATIC_DIR as LARGE_STATIC
from playwright.sync_api import Browser, JSHandle, Page, Route

ORIGIN = "http://ddviz.test"
STATIC = Path(__file__).parents[2] / "src" / "ddviz" / "static"
VIEWER_ORIGIN = "http://ddviewer.test"
VIEWER_STATIC = Path(__file__).parents[2] / "src" / "ddviewer" / "static"
COMMON_STATIC = Path(__file__).parents[2] / "src" / "ddcommon" / "static"
BLANK = '<!doctype html><html><head><meta charset="utf-8"></head><body></body></html>'
# Set explicitly: on Windows the registry may map .js to text/plain, which a
# module script refuses.
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html"}


def _fulfill(route: Route, path: str, folders: list[tuple[str, Path]]) -> None:
    """Answer `/` with a blank page, and a path under a prefix of `folders` (the first that fits) with the file of its folder; anything else is 404."""
    if path == "/":
        route.fulfill(body=BLANK, content_type="text/html")
        return
    found = next(((prefix, root) for prefix, root in folders if path.startswith(prefix)), None)
    file = None if found is None else (found[1] / path.removeprefix(found[0])).resolve()
    if file is None or not file.is_relative_to(found[1]) or not file.is_file():
        route.fulfill(status=404)
        return
    route.fulfill(
        path=file, content_type=TYPES.get(file.suffix, "application/octet-stream")
    )


def serve(route: Route) -> None:
    """Answer `/` with a blank page, `/static/large/<path>`, `/static/<path>` and `/common/<path>` with the file; anything else is 404."""
    path = route.request.url.removeprefix(ORIGIN).split("?")[0]
    _fulfill(route, path, [("/static/large/", LARGE_STATIC), ("/static/", STATIC), ("/common/", COMMON_STATIC)])


def serve_viewer(route: Route) -> None:
    """Answer `/` with a blank page, `/static/<path>` with the Viewer's file, `/large/<path>` with the large table's and `/common/<path>` with the shared one; anything else is 404."""
    path = route.request.url.removeprefix(VIEWER_ORIGIN).split("?")[0]
    _fulfill(route, path, [("/static/", VIEWER_STATIC), ("/large/", LARGE_STATIC), ("/common/", COMMON_STATIC)])


def open_blank(page: Page) -> Page:
    """Route the origin to the static files and open its blank page."""
    page.route(f"{ORIGIN}/**", serve)
    page.goto(f"{ORIGIN}/")
    return page


@pytest.fixture(scope="session")
def _js_page_and_fetch(browser: Browser) -> Iterator[tuple[Page, JSHandle]]:
    """Open the shared page and hold its own `window.fetch` outside the page, where no test reaches it."""
    page = open_blank(browser.new_page())
    fetch = page.evaluate_handle("() => window.fetch")
    yield page, fetch
    page.close()


@pytest.fixture(scope="session")
def js_page(_js_page_and_fetch: tuple[Page, JSHandle]) -> Page:
    """Return the blank page the tests of a session share."""
    return _js_page_and_fetch[0]


@pytest.fixture(autouse=True)
def _restore_fetch(request: pytest.FixtureRequest) -> Iterator[None]:
    """Put back the shared page's own `window.fetch` after a test that uses `js_page`.

    A test may stub `window.fetch` and leave it; the next test on the shared page
    would run on the stub (Issue #341). Tests without `js_page` do not open it.
    """
    if "js_page" not in request.fixturenames:
        yield
        return
    page, fetch = request.getfixturevalue("_js_page_and_fetch")
    yield
    page.evaluate("(f) => { window.fetch = f; }", fetch)


@pytest.fixture
def clock_page(browser: Browser) -> Iterator[Page]:
    """Return a page of its own, whose `page.clock` a test may install without touching `js_page`."""
    page = open_blank(browser.new_page())
    yield page
    page.close()


@pytest.fixture
def viewer_js_page(browser: Browser) -> Iterator[Page]:
    """Return a blank page of its own on the Viewer's origin: `/static/` and `/large/` as the Viewer's server serves them."""
    page = browser.new_page()
    page.route(f"{VIEWER_ORIGIN}/**", serve_viewer)
    page.goto(f"{VIEWER_ORIGIN}/")
    yield page
    page.close()

