"""E2E fixtures: the UI server on a free port, opened in a browser with its token.

Every page of a test may reach only the UI server: a request elsewhere is
aborted, and fails the test with its URL (`context`, Issue #377).
"""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import polars as pl
import pytest
import uvicorn
from fastapi import FastAPI
from playwright.sync_api import APIResponse, BrowserContext, Page, Route, expect

from ddviz.desktop.ports import browsable_socket
from ddviz.server.app import create_app
from ddviz.server.settings import Settings
from ddviz.server.settings_store import SettingsStore
from tests.shards import keep_shard

TOKEN = "secret-of-the-e2e-run"
# Records the time of the last mouse press on the plot, the presses plotly
# counts for its double click, which `wait_apart` waits from.
LAST_PRESS = """addEventListener("mousedown", (event) => {
  if (event.target.closest?.("#plot")) window.lastPress = performance.now();
}, true);"""
# How long an `expect` of an E2E test waits by default (Playwright's is 5 s).
# What a page shows often waits on several worker tasks in a row, each in a
# new process: under the load of a local parallel run (`-n`) they took over
# 5 s (Issue #645).
EXPECT_TIMEOUT_MS = 20_000


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep one shard of the E2E tests when `E2E_SHARD` is `<i>/<n>` (CI's matrix; `tests/shards.py`)."""
    keep_shard(config, items, "E2E_SHARD", lambda item: item.get_closest_marker("e2e") is not None)


def is_local(url: str) -> bool:
    """Return whether a page may request `url`: the UI server (``http://127.0.0.1:<port>``), ``data:`` or ``blob:``."""
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob"):
        return True
    return parts.scheme == "http" and parts.hostname == "127.0.0.1"


def fail_on_external(urls: list[str]) -> None:
    """Fail the test when its pages requested any of `urls`, named in the message."""
    if urls:
        pytest.fail("requests outside the UI server: " + ", ".join(urls), pytrace=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """Fail a test whose pages requested outside the UI server by its end; later requests fail its teardown (`context`)."""
    result = yield
    urls = getattr(item, "funcargs", {}).get("external_requests")
    if urls:
        found = list(urls)
        urls.clear()
        fail_on_external(found)
    return result


@pytest.fixture(autouse=True)
def expect_timeout() -> Iterator[None]:
    """Let every `expect` of an E2E test wait `EXPECT_TIMEOUT_MS`, and give Playwright's default back after it.

    The default is global to the process: given back, it stays 5 s for the
    JS tests of the same run. A test's own ``timeout=`` still wins.
    """
    expect.set_options(timeout=EXPECT_TIMEOUT_MS)
    yield
    expect.set_options(timeout=None)


@pytest.fixture
def external_requests() -> list[str]:
    """Return the URLs outside the UI server that the test's pages requested, in order."""
    return []


@pytest.fixture
def context(
    context: BrowserContext, external_requests: list[str], monkeypatch: pytest.MonkeyPatch
) -> Iterator[BrowserContext]:
    """Return pytest-playwright's context, whose requests outside the UI server are aborted and recorded.

    Every page of the test is in it (`page`, `app_page`); a recorded URL fails
    the test at its end. What a test's own ``page.route`` fulfills or aborts
    is sent nowhere and is not recorded. Its routes run before the context's,
    and its ``route.continue_()`` or ``route.fetch()`` would send the request
    without them: those stop an external request too.
    """

    def stop(route: Route) -> None:
        external_requests.append(route.request.url)
        route.abort()

    def guard(route: Route) -> None:
        if is_local(route.request.url):
            route.fallback()
        else:
            stop(route)

    send, fetch = Route.continue_, Route.fetch

    def continue_(route: Route, **overrides: object) -> None:
        if is_local(overrides.get("url") or route.request.url):
            send(route, **overrides)
        else:
            stop(route)

    def fetch_(route: Route, **overrides: object) -> APIResponse:
        url = overrides.get("url") or route.request.url
        if not is_local(url):
            stop(route)
            pytest.fail(f"route.fetch() outside the UI server: {url}", pytrace=False)
        return fetch(route, **overrides)

    monkeypatch.setattr(Route, "continue_", continue_)
    monkeypatch.setattr(Route, "fetch", fetch_)
    context.route("**/*", guard)
    yield context
    fail_on_external(external_requests)


@pytest.fixture
def settings() -> Settings:
    """Return the settings of the served app; a test parametrizes it to change them."""
    return Settings()


@pytest.fixture
def settings_store(settings: Settings) -> SettingsStore:
    """Return the settings store of the served app, holding `settings`; a test overrides it to save to a file."""
    return SettingsStore(settings)


@pytest.fixture
def desktop() -> bool:
    """Return whether the served page is the desktop window's, with its title bar; a test overrides it."""
    return False


@pytest.fixture
def initial_draw() -> dict | None:
    """Return the file of the drawing settings the served app opens with (Issue #287); a test overrides it."""
    return None


@contextmanager
def served(app: FastAPI) -> Generator[str]:
    """Serve `app` in a thread on a free port Chrome opens and yield its URL; stop it after.

    A page left open holds the shutdown with its event stream: the server
    cuts its connections after 5 seconds rather than waiting for them. The
    join's 30 seconds bound a server that does not stop at all.
    """
    sock = browsable_socket()
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=5)
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("the UI server did not start")
        thread.join(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(30)


def make_app(
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    desktop: bool,
    initial_draw: dict | None,
) -> FastAPI:
    """Return the UI server of `scatter_path`, with its task outputs in a new directory of `tmp_path`.

    Each server gets its own directory, so a test may serve several in turn.
    On Windows the previous server's directory can outlive it: its
    `workers.log` is still held for a few milliseconds by the interpreter
    the venv's `python.exe` launcher started, and the server's removal
    ignores the error.
    """
    root = Path(tempfile.mkdtemp(prefix="run-", dir=tmp_path))
    return create_app(
        [str(scatter_path)],
        False,
        root,
        tmp_path / "cache",
        tmp_path / "history",
        settings_store,
        TOKEN,
        desktop=desktop,
        initial_draw=initial_draw,
    )


@pytest.fixture
def app_url(
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    desktop: bool,
    initial_draw: dict | None,
) -> Iterator[str]:
    """Serve `scatter_path` in a thread on a free port and return its URL."""
    app = make_app(tmp_path, scatter_path, settings_store, desktop, initial_draw)
    with served(app) as url:
        yield url


@pytest.fixture
def bare_page(page: Page, app_url: str) -> Iterator[Page]:
    """Return the page of a test that routes requests before it opens `app_url` itself.

    It is not opened. Like `app_page`, it closes before the server stops.
    """
    yield page
    page.close()


def close_start_table(page: Page) -> None:
    """Hide the table of every row that Load opens over the whole builder (Issue #629), with the activity bar's table button.

    The table covers the zones, so a test that drops columns on them
    closes it first, as a user goes from the table to the graph. The click
    is dispatched, not pressed: it leaves the focus and where Tab starts as
    they were, which the tests of the keys expect.
    """
    button = page.locator("#activity .activity-table")
    expect(button).to_have_attribute("aria-pressed", "true")
    button.dispatch_event("click")
    expect(page.locator("#table")).to_be_hidden()


@pytest.fixture
def loaded_page(page: Page, app_url: str) -> Iterator[Page]:
    """Open the first URL with the token, which moves it into a cookie, and leave the table Load opens (Issue #629) as it is.

    The page closes before the server stops, so that its open event stream
    does not hold the server's shutdown.
    """
    page.add_init_script(LAST_PRESS)
    page.goto(f"{app_url}/?token={TOKEN}")
    yield page
    page.close()


def wait_columns_counted(page: Page) -> None:
    """Wait until the column list shows its non-null rows counted (or failed to be): the list stops moving.

    While they are counted, the count above the list ends in "(counting
    non-null rows)", which wraps to a second line in the pane on Windows.
    When the counts come (the list asks again a second later), the line goes
    and the list moves up 16px: a column pressed just before then starts the
    drag of the column below it, or none (Issue #749).
    """
    count = page.locator("#columns .column-count")
    expect(count).to_contain_text(" column")
    expect(count).not_to_contain_text("counting")


@pytest.fixture
def app_page(loaded_page: Page) -> Page:
    """Return `loaded_page` with the table Load opens hidden (`close_start_table`): the page on the graph, as before Issue #629, with the column list no longer moving (`wait_columns_counted`)."""
    close_start_table(loaded_page)
    wait_columns_counted(loaded_page)
    return loaded_page


@pytest.fixture
def join_paths(tmp_path: Path) -> list[Path]:
    """Write a table to join to `scatter_path` (Issue #344): two files of 1,500 rows, labels r0 to r1499, a color repeated and a score."""
    folder = tmp_path / "join"
    folder.mkdir()
    paths = []
    for name, start, stop in [("a.parquet", 0, 1000), ("b.parquet", 1000, 1500)]:
        n = range(start, stop)
        frame = pl.DataFrame(
            {
                "label": [f"r{i}" for i in n],
                "color": [["a", "b", "c"][i % 3] for i in n],
                "score": [i / 10 for i in n],
            }
        )
        paths.append(folder / name)
        frame.write_parquet(paths[-1])
    return paths


@pytest.fixture
def equal_paths(tmp_path: Path, scatter_frame: pl.DataFrame) -> list[Path]:
    """Write a table to join to `scatter_path` by ``label``: two files of its first 1,500 rows, ``color`` the same, ``facet`` another, and a score."""
    folder = tmp_path / "equal"
    folder.mkdir()
    paths = []
    for name, start, stop in [("a.parquet", 0, 1000), ("b.parquet", 1000, 1500)]:
        frame = scatter_frame.slice(start, stop - start).select(
            "label", "color", facet=pl.lit("z"), score=pl.col("x") * 10
        )
        paths.append(folder / name)
        frame.write_parquet(paths[-1])
    return paths
