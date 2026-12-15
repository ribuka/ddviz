"""Tests of the main page as the server returns it, in the window or a browser."""

from __future__ import annotations

from html.parser import HTMLParser

from ddviz.server.app import STATIC
from ddviz.server.page import index_page

TEMPLATE = STATIC / "index.html"


def test_a_browser_gets_the_page_as_it_is() -> None:
    """Without a title (``--port``), the page has no mark for the title bar."""
    page = index_page(TEMPLATE, None)
    assert page == TEMPLATE.read_text(encoding="utf-8")
    assert 'class="desktop"' not in page


def test_the_window_gets_the_title_bar_and_its_title() -> None:
    """In the window, the page is marked for the title bar and titled, with the title escaped."""
    page = index_page(TEMPLATE, "ddviz - a&b <1>.parquet")
    assert '<html lang="en" class="desktop" data-screen="graph">' in page
    assert "<title>ddviz - a&amp;b &lt;1&gt;.parquet</title>" in page
    assert '<script src="/static/js/titlebar.js"></script>' in page


def test_the_page_applies_the_caption_before_it_draws_the_title_bar() -> None:
    """The shared row's script and style (`/common/`) come before ddviz's title bar, whose row they lay out."""
    page = index_page(TEMPLATE, "ddviz - a.parquet")
    assert page.index('<script src="/common/caption.js"></script>') < page.index('<script src="/static/js/titlebar.js"></script>')
    assert page.index('href="/common/titlebar.css"') < page.index('href="/static/titlebar.css"')


class _Scripts(HTMLParser):
    """The attributes of each `<script>` of a page, in the order of the page."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Keep the attributes of a `<script>`."""
        if tag == "script":
            self.found.append(dict(attrs))


def scripts(page: str) -> list[dict[str, str | None]]:
    """Return the attributes of each `<script>` of `page`, in its order."""
    parser = _Scripts()
    parser.feed(page)
    return parser.found


def plotly_scripts(page: str) -> list[dict[str, str | None]]:
    """Return the `<script>`s of `page` that load plotly from the vendored files."""
    return [s for s in scripts(page) if (s.get("src") or "").startswith("/static/vendor/plotly")]


def test_the_page_loads_only_the_basic_plotly_bundle_deferred() -> None:
    """One script loads plotly, the basic partial bundle, with `defer`, so it holds neither the parsing of the page nor its modules."""
    [plotly] = plotly_scripts(index_page(TEMPLATE, None))
    assert "defer" in plotly
    assert (plotly["src"] or "").startswith("/static/vendor/plotly-basic-")


def test_plotly_comes_before_the_app_module() -> None:
    """The deferred plotly comes before `app.js` in the page, so it runs first and `Plotly` is there when the modules run."""
    page = index_page(TEMPLATE, None)
    found = scripts(page)
    [plotly] = plotly_scripts(page)
    app = {"type": "module", "src": "/static/js/app.js"}
    assert found.index(plotly) < found.index(app)


def test_the_plotly_bundle_the_page_loads_is_in_the_static_files() -> None:
    """The `src` of the plotly script names a file served from `STATIC`."""
    [plotly] = plotly_scripts(index_page(TEMPLATE, None))
    assert (STATIC / (plotly["src"] or "").removeprefix("/static/")).is_file()
