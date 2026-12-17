"""Tests of the window app running the UI server in a thread."""

from __future__ import annotations

import copy
import importlib.metadata
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

import pytest
import webview
from fastapi import FastAPI

from ddviz.desktop import ports
from ddviz.desktop.drawtab import tab_name
from ddviz.desktop.pages import CHOOSER, CLOSING, TITLE
from ddviz.desktop.recent import RecentFiles
from ddviz.desktop.window import (
    CHOOSE_ONE_DRAW_FILE,
    DROP_NOT_PARQUET,
    DROP_ONE_DRAW_FILE,
    DROP_UNREADABLE,
    OPEN_FILE_TYPES,
    OPENING_SCRIPT,
    _Api,
    _App,
    dropped_paths,
    no_parquet_message,
)
from ddviz.server.preferences import Preferences
from ddviz.server.settings import load_settings
from ddviz.server.settings_store import SettingsStore
from ddviz.shared.drawfile import DrawFileIO, build
from ddviz.shared.inputs import has_parquet_files, input_label
from tests.shared.test_drawfile import SETTINGS


def _recent(folder: Path) -> RecentFiles:
    """Return a recently opened list in `folder`, with the default limits."""
    return RecentFiles(folder / "recent.json", lambda: (1000, 183))


class _FakeWindow:
    """Records what the app does to its window."""

    def __init__(self, chosen: list[str] | None = None) -> None:
        self.title = ""
        self.url: str | None = None
        self.destroyed = False
        self.dialogs: list[object] = []
        self.scripts: list[str] = []
        # The scripts run before the first URL was loaded.
        self.scripts_at_url: list[str] | None = None
        # What the window was told to show, in order, with what the servers did.
        self.log: list[tuple] = []
        self._chosen = chosen

    def create_file_dialog(
        self, kind: object, allow_multiple: bool = False, **__: object
    ) -> list[str] | None:
        self.dialogs.append((kind, allow_multiple))
        return self._chosen

    def run_js(self, script: str) -> None:
        self.scripts.append(script)

    def load_url(self, url: str) -> None:
        if self.scripts_at_url is None:
            self.scripts_at_url = list(self.scripts)
        self.url = url
        self.log.append(("url", url))

    def load_html(self, content: str) -> None:
        self.log.append(("html", content))

    def destroy(self) -> None:
        self.destroyed = True


def _covered_once(window: _FakeWindow) -> None:
    """Assert that the chooser was covered with the spinner once, before the input's page loaded."""
    assert window.scripts.count(OPENING_SCRIPT) == 1
    assert OPENING_SCRIPT in window.scripts_at_url


def _hello(
    paths: list[str], recursive: bool, token: str, initial_draw: dict | None = None
) -> FastAPI:
    """Return an app that answers with the input and token it was built for, and with the drawing settings at `/initial-draw`."""
    app = FastAPI()

    @app.get("/")
    async def index(token: str) -> list:
        return [paths, recursive, token]

    @app.get("/initial-draw")
    async def initial() -> dict | None:
        return initial_draw

    return app


def test_the_window_shows_the_server_and_closing_stops_it(tmp_path: Path) -> None:
    """The window loads the server's page; stopping after the window closes is no failure."""
    window = _FakeWindow()
    app = _App(window, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    try:
        assert window.url is not None
        assert window.url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(window.url) as response:
            paths, recursive, token = json.load(response)
        assert paths == [str(tmp_path)]
        assert recursive is False
        assert window.url.endswith(f"/?token={token}")
        assert len(token) >= 32
        assert window.title == f"ddviz - {tmp_path.name}"
    finally:
        app.stop()
    assert not app.failed
    assert not window.destroyed
    # The loading page has its own spinner: the chooser's cover is not asked for.
    assert window.scripts == []


def test_a_port_chrome_refuses_is_not_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the first port picked is one Chrome refuses, the server listens on another one."""
    real = ports.browsable
    asked: list[int] = []

    def first_refused(port: int) -> bool:
        asked.append(port)
        return port != asked[0] and real(port)

    monkeypatch.setattr(ports, "browsable", first_refused)
    window = _FakeWindow()
    app = _App(window, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    try:
        assert app.port is not None
        assert app.port != asked[0]
        assert window.url is not None
        assert window.url.startswith(f"http://127.0.0.1:{app.port}/?token=")
        with urllib.request.urlopen(window.url) as response:
            paths, _, _ = json.load(response)
        assert paths == [str(tmp_path)]
    finally:
        app.stop()
    assert not app.failed


def test_a_server_that_stops_by_itself_closes_the_window(tmp_path: Path) -> None:
    """A server that fails to start fails the run and closes the window."""

    def broken(*_: str) -> Callable:
        async def app(scope: dict, receive: Callable, send: Callable) -> None:
            if scope["type"] == "lifespan":
                await receive()
                await send({"type": "lifespan.startup.failed", "message": "boom"})

        return app

    window = _FakeWindow()
    app = _App(window, ["data.parquet"], False, broken, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    app.stop()
    assert app.failed
    assert window.destroyed
    assert window.url is None


def test_without_an_input_the_chooser_waits(tmp_path: Path) -> None:
    """Without an input, starting opens nothing; cancelling closes the window normally."""
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    assert window.url is None
    assert window.dialogs == []
    app.cancel()
    app.stop()
    assert window.destroyed
    assert not app.failed


def test_cancelling_the_os_dialog_keeps_the_chooser(tmp_path: Path) -> None:
    """Without a file chosen, the window stays on the chooser."""
    window = _FakeWindow(chosen=None)
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("file", True)
    app.stop()
    assert window.dialogs == [(webview.FileDialog.OPEN, True)]
    assert window.url is None
    assert window.scripts == []
    assert not window.destroyed
    assert not app.failed


def test_a_chosen_folder_opens_with_its_subfolders_on_request(tmp_path: Path) -> None:
    """A folder dialog's choice starts the server once, reading subfolders when ticked."""
    _files(tmp_path, "data.parquet")
    window = _FakeWindow(chosen=[str(tmp_path)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("folder", True)
    try:
        with urllib.request.urlopen(window.url) as response:
            paths, recursive, _ = json.load(response)
        assert window.dialogs == [(webview.FileDialog.FOLDER, False)]
        assert (paths, recursive) == ([str(tmp_path)], True)
        first = window.url
        app.choose("folder", False)
        assert window.url == first
        _covered_once(window)
    finally:
        app.stop()
    assert not app.failed


def _error(text: str) -> str:
    """Return the chooser's script that shows `text` as its error."""
    return f"window.ddvizDropError({json.dumps(text)})"


@pytest.mark.parametrize(
    ("recursive", "text"),
    [(False, 'No .parquet files in "{}".'), (True, 'No .parquet files in "{}" or its subfolders.')],
    ids=["folder", "subfolders"],
)
def test_a_folder_without_parquet_files_keeps_the_chooser(
    tmp_path: Path, recursive: bool, text: str
) -> None:
    """A folder with no file to read tells so and opens nothing; a folder picked next opens (Issue #445)."""
    empty, data = tmp_path / "empty", tmp_path / "data"
    _files(empty, "notes.txt", "_tmp/a.parquet")
    _files(data, "a.parquet")
    window = _FakeWindow(chosen=[str(empty)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("folder", recursive)
    assert window.url is None
    assert window.scripts == [_error(text.format(empty))]
    assert no_parquet_message(str(empty), recursive) == text.format(empty)
    assert not window.destroyed
    assert not app.failed
    window._chosen = [str(data)]
    app.choose("folder", False)
    try:
        assert _get(window.url)[0] == [str(data)]
    finally:
        app.stop()
    _covered_once(window)
    assert not app.failed


def test_several_chosen_files_open_as_one_input(tmp_path: Path) -> None:
    """Files picked together start the server for all of them, without subfolders.

    The title names the first in reading order and how many more.
    """
    names = ["data_10.parquet", "data_1.parquet", "data_2.parquet"]
    for name in names:
        (tmp_path / name).touch()
    window = _FakeWindow(chosen=[str(tmp_path / n) for n in names])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("file", True)
    try:
        with urllib.request.urlopen(window.url) as response:
            paths, recursive, _ = json.load(response)
        assert window.dialogs == [(webview.FileDialog.OPEN, True)]
        assert paths == [str(tmp_path / n) for n in names]
        assert recursive is False
        assert window.title == "ddviz - data_1.parquet and 2 more"
        _covered_once(window)
    finally:
        app.stop()
    assert not app.failed


def _drop(*paths: Path | str | None, names: list[str] | None = None) -> dict:
    """Return a drop event as pywebview hands it over, with each path as its full path."""
    files = []
    for i, path in enumerate(paths):
        name = names[i] if names else Path(path).name
        item: dict = {"name": name, "size": 1, "type": ""}
        if path is not None:
            item["pywebviewFullPath"] = str(path)
        files.append(item)
    return {"type": "drop", "dataTransfer": {"files": files}}


def _files(folder: Path, *names: str) -> list[Path]:
    """Create empty files in a folder and return their paths."""
    for name in names:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).touch()
    return [folder / name for name in names]


def test_dropped_parquet_files_are_accepted_in_the_order_dropped(
    tmp_path: Path,
) -> None:
    """One or several Parquet files, in any case and with spaces or Japanese in the path."""
    files = _files(tmp_path, "日本語 フォルダ/data_10.parquet", "data_2.PARQUET")
    assert dropped_paths(_drop(files[0])) == ([str(files[0])], None)
    assert dropped_paths(_drop(*files)) == ([str(f) for f in files], None)


@pytest.mark.parametrize(
    ("make", "error"),
    [
        (lambda d: d / "sub", DROP_NOT_PARQUET),
        (lambda d: d / "folder.parquet", DROP_NOT_PARQUET),
        (lambda d: d / "data.csv", DROP_NOT_PARQUET),
        (lambda d: d / "gone.parquet", DROP_UNREADABLE),
        (lambda _: "relative.parquet", DROP_UNREADABLE),
        (lambda _: None, DROP_UNREADABLE),
    ],
    ids=["folder", "folder-named-parquet", "csv", "missing", "relative", "no-path"],
)
def test_one_bad_item_refuses_the_whole_drop(
    tmp_path: Path, make: Callable[[Path], Path | str | None], error: str
) -> None:
    """A folder or another kind of file, or a path unknown or gone, refuses every item."""
    (good,) = _files(tmp_path, "good.parquet")
    _files(tmp_path, "data.csv")
    (tmp_path / "sub").mkdir()
    (tmp_path / "folder.parquet").mkdir()
    bad = make(tmp_path)
    names = ["good.parquet", "unknown.parquet"] if bad is None else None
    assert dropped_paths(_drop(good, bad, names=names)) == ([], error)


def test_another_kind_of_file_outweighs_an_unknown_path(tmp_path: Path) -> None:
    """A drop that is both wrong and unreadable asks for Parquet files only."""
    (csv,) = _files(tmp_path, "data.csv")
    event = _drop(tmp_path / "gone.parquet", csv)
    assert dropped_paths(event) == ([], DROP_NOT_PARQUET)


def test_the_choosers_messages_are_in_english() -> None:
    """The chooser's errors and the dialog's kinds of files are the English of Issue #376."""
    assert DROP_NOT_PARQUET == "Drop only .parquet files."
    assert DROP_UNREADABLE == "Could not check the dropped files. Check the files and try again."
    assert DROP_ONE_DRAW_FILE == "Drop only one drawing settings file."
    assert CHOOSE_ONE_DRAW_FILE == "Select only one drawing settings file."
    assert OPEN_FILE_TYPES == ("Parquet (*.parquet)", "Drawing settings (*.json)", "All files (*.*)")


def test_a_drop_without_files_is_ignored() -> None:
    """A dropped link or text has no files: nothing opens and nothing is shown."""
    assert dropped_paths({"type": "drop", "dataTransfer": {"files": []}}) == ([], None)
    assert dropped_paths({"type": "drop"}) == ([], None)


def test_dropped_files_open_as_files_chosen_in_the_dialog_are(tmp_path: Path) -> None:
    """Valid files open once in natural order, without subfolders; later drops do nothing."""
    files = _files(tmp_path, "data_10.parquet", "data_2.parquet")
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(*files))
    try:
        with urllib.request.urlopen(window.url) as response:
            paths, recursive, _ = json.load(response)
        assert paths == [str(f) for f in files]
        assert recursive is False
        assert window.title == "ddviz - data_2.parquet and 1 more"
        first = window.url
        app.drop(_drop(*files))
        assert window.url == first
    finally:
        app.stop()
    _covered_once(window)
    assert window.dialogs == []
    assert not app.failed


def test_a_refused_drop_shows_why_and_a_later_drop_opens(tmp_path: Path) -> None:
    """A mixed drop opens nothing and tells why on the page; a valid drop after it opens."""
    good, csv = _files(tmp_path, "data.parquet", "data.csv")
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(good, csv))
    assert window.url is None
    assert window.scripts == [f"window.ddvizDropError({json.dumps(DROP_NOT_PARQUET)})"]
    app.drop(_drop(good))
    try:
        with urllib.request.urlopen(window.url) as response:
            paths, _, _ = json.load(response)
        assert paths == [str(good)]
    finally:
        app.stop()
    assert not app.failed


def test_a_drop_while_the_dialog_is_open_is_ignored(tmp_path: Path) -> None:
    """Only one input at a time: a drop during the OS dialog does nothing."""
    (good,) = _files(tmp_path, "data.parquet")

    class _Dropping(_FakeWindow):
        def create_file_dialog(
            self, *args: object, **kwargs: object
        ) -> list[str] | None:
            app.drop(_drop(good))
            return super().create_file_dialog(*args, **kwargs)

    window = _Dropping(chosen=None)
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("file", False)
    assert window.url is None
    app.drop(_drop(good))
    try:
        assert window.url is not None
    finally:
        app.stop()


class _Handlers(list):
    """Records handlers added with ``+=``, as pywebview's DOM events take them."""

    def __iadd__(self, handler: object) -> Self:
        self.append(handler)
        return self


class _Events:
    def __init__(self) -> None:
        self.drop = _Handlers()


class _Element:
    def __init__(self) -> None:
        self.events = _Events()


class _Dom:
    """Answers `get_element` with one area, present or not (another page)."""

    def __init__(self, area: bool = True) -> None:
        self.area = _Element()
        self.has_area = area
        self.selectors: list[str] = []

    def get_element(self, selector: str) -> _Element | None:
        self.selectors.append(selector)
        return self.area if self.has_area else None


def test_only_the_choosers_load_subscribes_to_drops(tmp_path: Path) -> None:
    """The chooser subscribes once, below the title bar; with an input given, nothing subscribes."""
    window = _FakeWindow()
    window.dom = _Dom()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.watch_drops()
    app.watch_drops()
    assert window.dom.selectors == ["#drop"]
    (handler,) = window.dom.area.events.drop
    assert handler.callback == app.drop
    assert handler.prevent_default

    given = _FakeWindow()
    given.dom = _Dom()
    _App(given, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path)).watch_drops()
    assert given.dom.selectors == []
    assert given.dom.area.events.drop == []


def test_a_page_without_the_drop_area_subscribes_later(tmp_path: Path) -> None:
    """A load whose page is not the chooser yet leaves the subscription to the chooser's load."""
    window = _FakeWindow()
    window.dom = _Dom(area=False)
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.watch_drops()
    window.dom.has_area = True
    app.watch_drops()
    assert len(window.dom.area.events.drop) == 1


def _recording(log: list[tuple]) -> Callable[[list[str], bool, str, dict | None], FastAPI]:
    """Return a factory of `_hello` apps that log their shutdown into `log`."""

    def make(
        paths: list[str], recursive: bool, token: str, initial_draw: dict | None = None
    ) -> FastAPI:
        @asynccontextmanager
        async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
            yield
            log.append(("shutdown", paths))

        app = _hello(paths, recursive, token, initial_draw)
        app.router.lifespan_context = lifespan
        return app

    return make


def _get(url: str) -> list:
    """Return the JSON a `_hello` app answers at `url`."""
    with urllib.request.urlopen(url) as response:
        return json.load(response)


def test_new_stops_the_server_and_shows_the_chooser_in_the_same_window(
    tmp_path: Path,
) -> None:
    """`New` shows the closing page, stops the server, then loads the chooser; the window stays."""
    window = _FakeWindow()
    app = _App(window, [str(tmp_path)], False, _recording(window.log), input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    first = window.url
    assert _get(first)[0] == [str(tmp_path)]
    app.new()
    try:
        assert window.log == [
            ("url", first),
            ("html", CLOSING),
            ("shutdown", [str(tmp_path)]),
            ("html", CHOOSER),
        ]
        assert window.title == TITLE
        with pytest.raises(urllib.error.URLError):
            urllib.request.urlopen(first, timeout=5)
    finally:
        app.stop()
    assert not window.destroyed
    assert not app.failed


def test_after_new_another_input_opens_on_a_new_server(tmp_path: Path) -> None:
    """The chooser shown by `New` opens another input with a new port and token."""
    first_input, other = tmp_path / "a", tmp_path / "other"
    first_input.mkdir()
    _files(other, "data.parquet")
    window = _FakeWindow(chosen=[str(other)])
    app = _App(window, [str(first_input)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    first = window.url
    _, _, first_token = _get(first)
    app.new()
    app.choose("folder", False)
    try:
        assert window.url != first
        paths, _, token = _get(window.url)
        assert paths == [str(other)]
        assert token != first_token
        assert window.title == "ddviz - other"
    finally:
        app.stop()
    assert not window.destroyed
    assert not app.failed


def test_the_port_allowed_is_the_open_inputs_server_from_before_its_page_loads(
    tmp_path: Path,
) -> None:
    """`port` (the window's navigations, `OfflineGuard`) is the server's when its page is loaded, and None after `New`."""

    class Watching(_FakeWindow):
        def load_url(self, url: str) -> None:
            super().load_url(url)
            ports.append((urlsplit(url).port, app.port))

    ports: list[tuple] = []
    _files(tmp_path, "data.parquet")
    window = Watching(chosen=[str(tmp_path)])
    app = _App(window, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    assert app.port is None
    app.start()
    app.new()
    try:
        assert app.port is None
        app.choose("folder", False)
        assert [shown for shown, _ in ports] == [allowed for _, allowed in ports]
        assert len({shown for shown, _ in ports}) == 2
        assert app.port == ports[-1][0]
    finally:
        app.stop()


def test_new_runs_once_and_only_with_an_input_shown(tmp_path: Path) -> None:
    """`New` before an input, twice in a row, or during another `New` stops and loads once."""
    idle = _FakeWindow()
    _App(idle, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path)).new()
    assert idle.log == []

    class _Renewing(_FakeWindow):
        def load_html(self, content: str) -> None:
            super().load_html(content)
            app.new()  # again, while the first is under way

    window = _Renewing()
    app = _App(window, [str(tmp_path)], False, _recording(window.log), input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    app.new()
    app.new()
    app.stop()
    assert [entry[0] for entry in window.log] == ["url", "html", "shutdown", "html"]
    assert not window.destroyed
    assert not app.failed


def test_cancelling_the_dialog_after_new_keeps_the_chooser(tmp_path: Path) -> None:
    """After `New`, a cancelled OS dialog starts no server."""
    window = _FakeWindow(chosen=None)
    app = _App(window, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    first = window.url
    app.new()
    app.choose("file", False)
    app.stop()
    assert window.url == first
    assert window.log[-1] == ("html", CHOOSER)
    assert window.title == TITLE
    assert not window.destroyed
    assert not app.failed


def test_files_dropped_on_the_chooser_after_new_open(tmp_path: Path) -> None:
    """Started with an input, the chooser that `New` shows subscribes to drops, which open."""
    (good,) = _files(tmp_path, "data.parquet")
    window = _FakeWindow()
    window.dom = _Dom()
    app = _App(window, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    app.watch_drops()
    assert window.dom.area.events.drop == []
    first = window.url
    app.new()
    app.watch_drops()
    (handler,) = window.dom.area.events.drop
    handler.callback(_drop(good))
    try:
        assert window.url != first
        assert _get(window.url)[0] == [str(good)]
        assert window.title == "ddviz - data.parquet"
    finally:
        app.stop()
    assert not app.failed


def test_quit_closes_the_window_as_the_close_button_does(tmp_path: Path) -> None:
    """`Quit` closes the window; stopping afterwards is no failure."""
    window = _FakeWindow()
    app = _App(window, [str(tmp_path)], False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.start()
    app.quit()
    app.stop()
    assert window.destroyed
    assert not app.failed


def test_the_api_has_no_cancel_and_quit_closes_the_window(tmp_path: Path) -> None:
    """The chooser has no cancel button: the app menu's `Quit` (or the close button) closes the window."""
    assert not hasattr(_Api, "cancel")
    window = _FakeWindow()
    api = _Api(None)
    api.app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    api.quit()
    api.app.stop()
    assert window.destroyed
    assert not api.app.failed


def test_version_is_the_packages_from_the_version_file(tmp_path: Path) -> None:
    """`Version` is the installed package's version, which is the repository's VERSION."""
    app = _App(_FakeWindow(), None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    version = (Path(__file__).parents[2] / "VERSION").read_text(encoding="utf-8")
    assert app.version() == importlib.metadata.version("ddviz") == version.strip()


def _settings_app(store: SettingsStore) -> Callable[[list[str], bool, str, dict | None], FastAPI]:
    """Return what builds an app answering with its input and the opacity of `store` in effect, as the UI server reads it."""

    def make(
        paths: list[str], recursive: bool, token: str, initial_draw: dict | None = None
    ) -> FastAPI:
        app = FastAPI()

        @app.get("/")
        async def index(token: str) -> list:
            return [paths, store.current.plot.legend.inactive_opacity]

        return app

    return make


def test_the_preferences_are_read_and_saved_through_the_window(tmp_path: Path) -> None:
    """The page's API gives the dialog's items and values, and a save writes the local file and returns the new values; a wrong one returns the error."""
    shared = tmp_path / "config" / "settings.toml"
    shared.parent.mkdir()
    store = SettingsStore.load(shared)
    api = _Api(Preferences(store))
    state = api.settings()
    assert state["items"][0]["key"] == "plot.legend.inactive_opacity"
    assert state["values"]["plot.legend.inactive_opacity"] == 0.15
    saved = api.save_settings({"plot.legend.inactive_opacity": 0.4})
    assert saved["values"]["plot.legend.inactive_opacity"] == 0.4
    assert load_settings(shared).plot.legend.inactive_opacity == 0.4
    assert "error" in api.save_settings({"plot.max_levels": 0})
    assert api.settings()["values"]["plot.max_levels"] == 100


def test_preferences_saved_on_the_chooser_last_across_loads_and_new(
    tmp_path: Path,
) -> None:
    """A value saved on the chooser reaches the input loaded next; one saved on the graph's page reaches the input loaded after `New`."""
    first_input, other = tmp_path / "a", tmp_path / "other"
    _files(first_input, "data.parquet")
    _files(other, "data.parquet")
    shared = tmp_path / "config" / "settings.toml"
    shared.parent.mkdir()
    store = SettingsStore.load(shared)
    api = _Api(Preferences(store))
    window = _FakeWindow(chosen=[str(first_input)])
    app = _App(window, None, False, _settings_app(store), input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    api.app = app
    app.start()
    try:
        assert "error" not in api.save_settings({"plot.legend.inactive_opacity": 0.3})
        app.choose("folder", False)
        assert _get(window.url) == [[str(first_input)], 0.3]
        assert "error" not in api.save_settings({"plot.legend.inactive_opacity": 0.7})
        assert _get(window.url) == [[str(first_input)], 0.7]
        app.new()
        assert api.settings()["values"]["plot.legend.inactive_opacity"] == 0.7
        window._chosen = [str(other)]
        app.choose("folder", False)
        assert _get(window.url) == [[str(other)], 0.7]
    finally:
        app.stop()
    assert SettingsStore.load(shared).current.plot.legend.inactive_opacity == 0.7
    assert not app.failed


# ---- the file of the drawing settings (Issue #287) ----



def _draw_file(
    json_path: Path, paths: list[Path], recursive: bool = False, join: list[Path] | None = None
) -> dict:
    """Write a file of the drawing settings for `paths` at `json_path`, joined by ``id`` to `join` if given; return its content."""
    joined = None
    if join is not None:
        joined = {
            "paths": [str(p) for p in join],
            "recursive": False,
            "kind": "key",
            "keys": [{"left": "id", "right": "id"}],
            "columns": None,
            "same_names": "skip_equal",
        }
    content = build(
        copy.deepcopy(SETTINGS),
        {"a": "numeric"},
        [str(p) for p in paths],
        recursive,
        json_path,
        "0.0.0",
        join=joined,
    )
    json_path.write_text(json.dumps(content), encoding="utf-8")
    return content


def _initial_draw(window: _FakeWindow) -> dict | None:
    """Return the drawing settings the server shown was built with."""
    return _get(window.url.replace("/?token=", "/initial-draw?token="))


def test_a_dropped_draw_file_alone_is_accepted(tmp_path: Path) -> None:
    """One `.json` file, in any case, is taken as it is."""
    (drawn,) = _files(tmp_path, "graph.ddviz.JSON")
    assert dropped_paths(_drop(drawn)) == ([str(drawn)], None)


@pytest.mark.parametrize(
    "names",
    [["a.json", "b.json"], ["a.json", "data.parquet"], ["data.parquet", "a.json"]],
    ids=["two", "with-parquet", "after-parquet"],
)
def test_a_draw_file_with_anything_else_is_refused(tmp_path: Path, names: list[str]) -> None:
    """Two `.json` files, or one with Parquet files, refuse the whole drop."""
    files = _files(tmp_path, *names)
    assert dropped_paths(_drop(*files)) == ([], DROP_ONE_DRAW_FILE)


def test_a_dropped_draw_file_opens_its_data_with_its_settings(tmp_path: Path) -> None:
    """The data at the file's absolute paths opens, with the file's subfolder setting, and the server gets the file."""
    data = tmp_path / "data"
    _files(data, "sub/a.parquet")
    content = _draw_file(tmp_path / "graph.json", [data], recursive=True)
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    try:
        paths, recursive, _ = _get(window.url)
        assert paths == [str(data)]
        assert recursive is True
        assert _initial_draw(window) == content
    finally:
        app.stop()
    _covered_once(window)


def test_a_moved_draw_file_finds_its_data_from_where_it_is(tmp_path: Path) -> None:
    """Moved with its data, the file finds the data at its path from the file, and opens it from the dialog."""
    old, new = tmp_path / "old", tmp_path / "new"
    _files(old, "sub/a.parquet", "sub/b.parquet")
    _draw_file(old / "graph.json", [old / "sub" / "a.parquet", old / "sub" / "b.parquet"])
    old.rename(new)
    window = _FakeWindow(chosen=[str(new / "graph.json")])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("file", False)
    try:
        paths, _, _ = _get(window.url)
        assert paths == [str(new / "sub" / "a.parquet"), str(new / "sub" / "b.parquet")]
        assert _initial_draw(window)["settings"] == SETTINGS
    finally:
        app.stop()


def test_data_not_found_waits_for_other_data_or_is_dropped(tmp_path: Path) -> None:
    """Without its data, the chooser says so; the data picked next opens with the settings, unless they were dropped."""
    (gone,) = _files(tmp_path, "gone.parquet")
    content = _draw_file(tmp_path / "graph.json", [gone])
    gone.unlink()
    (other,) = _files(tmp_path, "other.parquet")
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    assert window.url is None
    text = f'Data for the drawing settings "graph.json" was not found: {gone}. Choose the data.'
    assert window.scripts == [f"window.ddvizPendingDraw({json.dumps(text)})"]
    app.drop(_drop(other))
    try:
        assert _get(window.url)[0] == [str(other)]
        assert _initial_draw(window) == content
    finally:
        app.stop()
    _covered_once(window)

    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    app.forget_draw()
    assert OPENING_SCRIPT not in window.scripts
    app.drop(_drop(other))
    try:
        assert _initial_draw(window) is None
    finally:
        app.stop()


def test_draw_file_data_without_parquet_files_leaves_the_chooser_as_it_was(
    tmp_path: Path,
) -> None:
    """A file of the drawing settings whose data is a folder with no file to read tells so, and leaves no settings for the data picked next (Issue #445)."""
    empty, data = tmp_path / "empty", tmp_path / "data"
    empty.mkdir()
    _files(data, "a.parquet")
    _draw_file(tmp_path / "graph.json", [empty])
    window = _FakeWindow(chosen=[str(data)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    assert window.url is None
    assert window.scripts == [_error(no_parquet_message(str(empty), False))]
    app.choose("folder", False)
    try:
        assert _get(window.url)[0] == [str(data)]
        assert _initial_draw(window) is None
    finally:
        app.stop()


def test_a_folder_without_parquet_files_keeps_the_settings_waiting_for_data(
    tmp_path: Path,
) -> None:
    """With the settings' data not found, a folder with no file to read tells so; the data picked next opens with the settings (Issue #445)."""
    (gone,) = _files(tmp_path, "gone.parquet")
    content = _draw_file(tmp_path / "graph.json", [gone])
    gone.unlink()
    empty, data = tmp_path / "empty", tmp_path / "data"
    empty.mkdir()
    _files(data, "a.parquet")
    window = _FakeWindow(chosen=[str(empty)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    shown = len(window.scripts)
    app.choose("folder", False)
    assert window.url is None
    assert window.scripts[shown:] == [_error(no_parquet_message(str(empty), False))]
    window._chosen = [str(data)]
    app.choose("folder", False)
    try:
        assert _get(window.url)[0] == [str(data)]
        assert _initial_draw(window) == content
    finally:
        app.stop()
    _covered_once(window)


# ---- the table joined, in the file of the drawing settings (Issue #345) ----


def _join_text(name: str, missing: list[Path]) -> str:
    """Return the chooser's script that asks for the table joined to the settings of `name`."""
    text = (
        f'Data to join for the drawing settings "{name}" was not found: '
        f"{', '.join(str(p) for p in missing)}. Choose the data to join."
    )
    return f"window.ddvizPendingDraw({json.dumps(text)}, true)"


def _joined_from(content: dict, paths: list[Path], recursive: bool) -> dict:
    """Return `content` with its table joined at `paths`, as the server is handed it."""
    join = {**content["source"]["join"], "paths": [str(p) for p in paths], "recursive": recursive}
    return {**content, "source": {**content["source"], "join": join}}


def test_a_moved_draw_file_finds_its_table_joined_from_where_it_is(tmp_path: Path) -> None:
    """Moved with its data, the file finds the table joined at its path from the file; the server gets that path."""
    old, new = tmp_path / "old", tmp_path / "new"
    _files(old, "a.parquet", "lots/b.parquet")
    content = _draw_file(old / "graph.json", [old / "a.parquet"], join=[old / "lots" / "b.parquet"])
    old.rename(new)
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(new / "graph.json"))
    try:
        assert _get(window.url)[0] == [str(new / "a.parquet")]
        assert _initial_draw(window)["source"]["join"] == {
            **content["source"]["join"],
            "paths": [str(new / "lots" / "b.parquet")],
        }
    finally:
        app.stop()
    _covered_once(window)


def test_a_table_joined_not_found_waits_for_the_one_picked(tmp_path: Path) -> None:
    """With its input found and its table joined not, nothing opens until a table is picked: a folder with its subfolders' choice joins in its place."""
    (data, gone) = _files(tmp_path, "data.parquet", "gone.parquet")
    content = _draw_file(tmp_path / "graph.json", [data], join=[gone])
    gone.unlink()
    lots = tmp_path / "lots"
    _files(lots, "b.parquet")
    window = _FakeWindow(chosen=[str(lots)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    assert window.url is None
    assert window.scripts == [_join_text("graph.json", [gone])]
    app.choose("folder", True)
    try:
        assert _get(window.url)[:2] == [[str(data)], False]
        assert _initial_draw(window) == _joined_from(content, [lots], True)
    finally:
        app.stop()
    _covered_once(window)


def test_a_folder_without_parquet_files_keeps_the_input_waiting_for_its_join(
    tmp_path: Path,
) -> None:
    """While the table joined is asked for, a folder with no file to read tells so; the table picked next joins (Issue #445)."""
    (data, gone) = _files(tmp_path, "data.parquet", "gone.parquet")
    content = _draw_file(tmp_path / "graph.json", [data], join=[gone])
    gone.unlink()
    empty, lots = tmp_path / "empty", tmp_path / "lots"
    empty.mkdir()
    _files(lots, "b.parquet")
    window = _FakeWindow(chosen=[str(empty)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    shown = len(window.scripts)
    app.choose("folder", False)
    assert window.url is None
    assert window.scripts[shown:] == [_error(no_parquet_message(str(empty), False))]
    window._chosen = [str(lots)]
    app.choose("folder", False)
    try:
        assert _get(window.url)[0] == [str(data)]
        assert _initial_draw(window) == _joined_from(content, [lots], False)
    finally:
        app.stop()
    _covered_once(window)


def test_an_input_and_its_table_joined_not_found_are_asked_for_in_turn(tmp_path: Path) -> None:
    """Without either, the chooser asks for the input; once it is picked, for the table joined; a file picked joins with recursive false."""
    (gone, gone_join, other, picked) = _files(
        tmp_path, "gone.parquet", "gone_join.parquet", "other.parquet", "picked.parquet"
    )
    content = _draw_file(tmp_path / "graph.json", [gone], join=[gone_join])
    gone.unlink()
    gone_join.unlink()
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    text = f'Data for the drawing settings "graph.json" was not found: {gone}. Choose the data.'
    assert window.scripts == [f"window.ddvizPendingDraw({json.dumps(text)})"]
    app.drop(_drop(other))
    assert window.url is None
    assert window.scripts[1:] == [_join_text("graph.json", [gone_join])]
    app.drop(_drop(picked))
    try:
        assert _get(window.url)[0] == [str(other)]
        assert _initial_draw(window) == _joined_from(content, [picked], False)
    finally:
        app.stop()


def test_without_the_join_the_input_opens_with_no_join(tmp_path: Path) -> None:
    """`Open without the join` opens the input waiting, with the settings' join null."""
    (data, gone) = _files(tmp_path, "data.parquet", "gone.parquet")
    content = _draw_file(tmp_path / "graph.json", [data], join=[gone])
    gone.unlink()
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    assert window.url is None
    assert OPENING_SCRIPT not in window.scripts
    app.forget_join()
    try:
        assert _get(window.url)[0] == [str(data)]
        assert _initial_draw(window) == {**content, "source": {**content["source"], "join": None}}
    finally:
        app.stop()
    _covered_once(window)


def test_forgetting_the_settings_drops_the_input_waiting_for_its_join(tmp_path: Path) -> None:
    """`Don't use the drawing settings` drops the settings and the input waiting: the data picked next opens alone, without them."""
    (data, gone, other) = _files(tmp_path, "data.parquet", "gone.parquet", "other.parquet")
    _draw_file(tmp_path / "graph.json", [data], join=[gone])
    gone.unlink()
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    app.forget_draw()
    app.forget_join()
    assert window.url is None
    assert OPENING_SCRIPT not in window.scripts
    app.drop(_drop(other))
    try:
        assert _get(window.url)[0] == [str(other)]
        assert _initial_draw(window) is None
    finally:
        app.stop()


def _answered(window: _FakeWindow, call: Callable[[], None]) -> str | None:
    """Run `call` as pywebview runs a call from the page's JS API; return the URL shown when its result is handed back.

    pywebview hands the result to the page in the thread of the call, after
    the call returns.
    """
    shown: list[str | None] = []

    def bridge() -> None:
        call()
        shown.append(window.url)

    thread = threading.Thread(target=bridge)
    thread.start()
    thread.join()
    return shown[0]


def _loaded(window: _FakeWindow) -> str:
    """Wait until the window loads a URL, and return it."""
    deadline = time.monotonic() + 10
    while window.url is None:
        assert time.monotonic() < deadline, "the window loaded no URL"
        time.sleep(0.01)
    return window.url


def test_files_chosen_through_the_api_load_once_the_call_is_answered(tmp_path: Path) -> None:
    """The chooser gets the result of `choose` before the input's page loads (Issue #589).

    Loaded earlier, the input's page would get the result in place of the
    chooser, and pywebview logs a `JavascriptException`.
    """
    (data,) = _files(tmp_path, "data.parquet")
    window = _FakeWindow(chosen=[str(data)])
    api = _Api(None)
    api.app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    try:
        assert _answered(window, lambda: api.choose("file", False)) is None
        assert _get(_loaded(window))[0] == [str(data)]
    finally:
        api.app.stop()
    _covered_once(window)
    assert not api.app.failed


def test_without_the_join_through_the_api_the_input_loads_once_the_call_is_answered(
    tmp_path: Path,
) -> None:
    """The chooser gets the result of `forget_join` before the input's page loads (Issue #589)."""
    (data, gone) = _files(tmp_path, "data.parquet", "gone.parquet")
    _draw_file(tmp_path / "graph.json", [data], join=[gone])
    gone.unlink()
    window = _FakeWindow()
    api = _Api(None)
    api.app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    api.app.drop(_drop(tmp_path / "graph.json"))
    try:
        assert _answered(window, api.forget_join) is None
        assert _get(_loaded(window))[0] == [str(data)]
    finally:
        api.app.stop()
    _covered_once(window)


def test_another_draw_file_replaces_the_one_waiting_for_its_join(tmp_path: Path) -> None:
    """A file of the drawing settings opened while the table joined is asked for replaces the settings and the input waiting."""
    (data, gone, second_data) = _files(tmp_path, "data.parquet", "gone.parquet", "second.parquet")
    _draw_file(tmp_path / "graph.json", [data], join=[gone])
    gone.unlink()
    second = _draw_file(tmp_path / "second.json", [second_data])
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    assert window.url is None
    app.drop(_drop(tmp_path / "second.json"))
    try:
        assert _get(window.url)[0] == [str(second_data)]
        assert _initial_draw(window) == second
    finally:
        app.stop()


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("{", "Could not read the drawing settings file: not JSON ("),
        (
            '{"format": "x"}',
            "Could not read the drawing settings file: format is not ddviz-draw-settings",
        ),
        (
            '{"format": "ddviz-draw-settings", "version": 5}',
            "These drawing settings cannot be read (version 5; this ddviz reads version 18).",
        ),
    ],
    ids=["json", "format", "version"],
)
def test_an_unreadable_draw_file_tells_why_and_keeps_the_chooser(
    tmp_path: Path, text: str, error: str
) -> None:
    """A file that cannot be read opens nothing and shows why."""
    (tmp_path / "bad.json").write_text(text, encoding="utf-8")
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "bad.json"))
    assert window.url is None
    (script,) = window.scripts
    shown = json.loads(script.removeprefix("window.ddvizDropError(").removesuffix(")"))
    assert shown.startswith(error)


@pytest.mark.parametrize(
    ("part", "key", "value", "reason"),
    [
        (None, "elements", ..., "key settings.elements is missing"),
        ("options", "smoothing", None, "key settings.options.smoothing has a value of the wrong shape"),
        ("options", "smoothing", {}, "key settings.options.smoothing.method is missing"),
    ],
    ids=["elements", "smoothing-null", "smoothing-empty"],
)
def test_settings_the_page_cannot_apply_keep_the_chooser(
    tmp_path: Path, part: str | None, key: str, value: object, reason: str
) -> None:
    """A saved file whose settings lack a key the page reads, or hold it in another form, opens no data and tells which (review of PR #336)."""
    (data,) = _files(tmp_path, "data.parquet")
    content = _draw_file(tmp_path / "graph.json", [data])
    place = content["settings"] if part is None else content["settings"][part]
    if value is ...:
        del place[key]
    else:
        place[key] = value
    (tmp_path / "graph.json").write_text(json.dumps(content), encoding="utf-8")
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(tmp_path / "graph.json"))
    assert window.url is None
    error = f"Could not read the drawing settings file: {reason}"
    assert window.scripts == [f"window.ddvizDropError({json.dumps(error)})"]


def test_the_dialog_offers_draw_files_and_takes_one_alone(tmp_path: Path) -> None:
    """The file dialog lists the drawing settings beside Parquet; one with other files is refused."""
    drawn, data = _files(tmp_path, "graph.json", "data.parquet")
    kinds: list[object] = []

    class _Kinds(_FakeWindow):
        def create_file_dialog(self, *args: object, **kwargs: object) -> list[str] | None:
            kinds.append(kwargs.get("file_types"))
            return super().create_file_dialog(*args, **kwargs)

    window = _Kinds(chosen=[str(drawn), str(data)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.choose("file", False)
    assert kinds == [("Parquet (*.parquet)", "Drawing settings (*.json)", "All files (*.*)")]
    assert kinds == [OPEN_FILE_TYPES]
    assert window.url is None
    assert window.scripts == [f"window.ddvizDropError({json.dumps(CHOOSE_ONE_DRAW_FILE)})"]


def test_saving_a_draw_file_writes_it_with_the_paths_from_it(tmp_path: Path) -> None:
    """The settings sent are written where the dialog says, with the input's paths from there; a closed dialog writes nothing."""
    (data,) = _files(tmp_path, "data/sales.parquet")
    content = build(SETTINGS, {}, [str(data)], False, None, "0.0.0")
    target = tmp_path / "graphs" / "mine.json"
    target.parent.mkdir()
    asked: list[dict] = []

    class _Saving(_FakeWindow):
        def create_file_dialog(self, *args: object, **kwargs: object) -> list[str] | None:
            asked.append(kwargs)
            return super().create_file_dialog(*args, **kwargs)

    window = _Saving(chosen=[str(target)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    assert app.save_draw_file(json.dumps(content), None) == {"saved": "mine.json", "path": str(target)}
    assert window.dialogs == [(webview.FileDialog.SAVE, False)]
    assert asked[0]["save_filename"] == "sales.ddviz.json"
    assert asked[0]["directory"] == str(data.parent)
    assert asked[0]["file_types"] == ("Drawing settings (*.json)",)
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["source"]["relative"] == [str(Path("..") / "data" / "sales.parquet")]
    assert saved["settings"] == SETTINGS


def test_a_save_without_a_file_closed_or_failed_writes_nothing(tmp_path: Path) -> None:
    """Without a file of the drawing settings, a closed dialog writes nothing, and a target that cannot be written tells why."""
    (data,) = _files(tmp_path, "data/sales.parquet")
    content = build(SETTINGS, {}, [str(data)], False, None, "0.0.0")
    window = _FakeWindow(chosen=None)
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    assert app.save_draw_file(json.dumps(content), None) is None
    window._chosen = [str(tmp_path / "missing" / "x.json")]
    assert "error" in app.save_draw_file(json.dumps(content), None)
    assert window.dialogs == [(webview.FileDialog.SAVE, False)] * 2


@pytest.mark.parametrize(
    ("kind", "chosen", "dialog", "paths"),
    [
        ("files", ["a.parquet", "b.parquet"], (webview.FileDialog.OPEN, True), ["a.parquet", "b.parquet"]),
        ("folder", ["data"], (webview.FileDialog.FOLDER, False), ["data"]),
        ("files", None, (webview.FileDialog.OPEN, True), None),
        ("folder", None, (webview.FileDialog.FOLDER, False), None),
    ],
    ids=["files", "folder", "files-cancelled", "folder-cancelled"],
)
def test_the_table_to_join_is_chosen_with_the_os_dialog(
    kind: str, chosen: list[str] | None, dialog: tuple, paths: list[str] | None, tmp_path: Path
) -> None:
    """`choose_join` asks for Parquet files (several, of Parquet only) or a folder, and returns the paths, or None when cancelled (Issue #344)."""
    asked: list[dict] = []

    class _Joining(_FakeWindow):
        def create_file_dialog(self, *args: object, **kwargs: object) -> list[str] | None:
            asked.append(kwargs)
            return super().create_file_dialog(*args, **kwargs)

    window = _Joining(chosen=chosen)
    api = _Api(None)
    api.app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    assert api.choose_join(kind) == paths
    assert window.dialogs == [dialog]
    if kind == "files":
        assert asked[0]["file_types"] == ("Parquet (*.parquet)",)
    assert window.url is None


def test_another_kind_of_join_dialog_is_refused(tmp_path: Path) -> None:
    """`choose_join` opens no dialog for a kind it does not know."""
    window = _FakeWindow(chosen=["a.parquet"])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    with pytest.raises(ValueError, match="unknown kind"):
        app.choose_join("file")
    assert window.dialogs == []


# ---- the recently opened list, opening from the graph, and saving to the file (Issue #759) ----


def _listed(recent: RecentFiles) -> list[tuple]:
    """Return the kind, paths and subfolders of each item of the list, newest first."""
    return [(e["kind"], e["paths"], e["recursive"]) for e in recent.entries()]


def test_files_chosen_in_the_dialog_are_recorded(tmp_path: Path) -> None:
    """Parquet files opened from the chooser's dialog are listed as one item, with their absolute paths in order."""
    a, b = _files(tmp_path, "data/b.parquet", "data/a.parquet")
    recent = _recent(tmp_path)
    window = _FakeWindow(chosen=[str(a), str(b)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.choose("file", False)
    app.stop()
    assert _listed(recent) == [("files", [str(a.resolve()), str(b.resolve())], False)]
    assert recent.last_recursive() is False


@pytest.mark.parametrize("recursive", [True, False], ids=["subfolders", "folder"])
def test_a_folder_chosen_is_recorded_with_its_subfolders_choice(tmp_path: Path, recursive: bool) -> None:
    """A folder opened from the chooser's `Open folder…` is listed with whether its subfolders are read, which `Open folder…` keeps as its last choice."""
    data = tmp_path / "data"
    _files(data, "a.parquet", "sub/b.parquet")
    recent = _recent(tmp_path)
    recent.set_last_recursive(not recursive)
    window = _FakeWindow(chosen=[str(data)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.choose("folder", recursive)
    app.stop()
    assert _listed(recent) == [("folder", [str(data.resolve())], recursive)]
    assert recent.last_recursive() is recursive


def test_a_folder_without_parquet_files_is_not_recorded(tmp_path: Path) -> None:
    """A folder the chooser refuses opens nothing: neither it nor the subfolders' choice is written."""
    empty = tmp_path / "empty"
    empty.mkdir()
    recent = _recent(tmp_path)
    window = _FakeWindow(chosen=[str(empty)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.choose("folder", True)
    app.stop()
    assert recent.entries() == []
    assert recent.last_recursive() is False


def test_dropped_files_are_recorded(tmp_path: Path) -> None:
    """Parquet files dropped on the chooser are listed as files chosen in the dialog are."""
    files = _files(tmp_path, "a.parquet", "b.parquet")
    recent = _recent(tmp_path)
    app = _App(_FakeWindow(), None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.drop(_drop(*files))
    app.stop()
    assert _listed(recent) == [("files", [str(f.resolve()) for f in files], False)]


@pytest.mark.parametrize("recursive", [True, False], ids=["subfolders", "folder"])
def test_the_command_lines_input_is_recorded_without_the_subfolders_choice(
    tmp_path: Path, recursive: bool
) -> None:
    """A folder given on the command line is listed with its subfolders; `Open folder…`'s last choice stays."""
    data = tmp_path / "data"
    _files(data, "a.parquet")
    recent = _recent(tmp_path)
    app = _App(_FakeWindow(), [str(data)], recursive, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.start()
    app.stop()
    assert _listed(recent) == [("folder", [str(data.resolve())], recursive)]
    assert recent.last_recursive() is False


def test_an_input_that_fails_to_open_is_not_recorded(tmp_path: Path) -> None:
    """When the server cannot be built, the window closes and nothing is listed."""
    (data,) = _files(tmp_path, "a.parquet")

    def failing(*_: object) -> object:
        raise RuntimeError("boom")

    recent = _recent(tmp_path)
    window = _FakeWindow(chosen=[str(data)])
    app = _App(window, None, False, failing, input_label, has_parquet_files, DrawFileIO(), recent)
    app.choose("file", False)
    app.stop()
    assert app.failed
    assert window.destroyed
    assert recent.entries() == []


def test_a_draw_file_opened_is_recorded_alone(tmp_path: Path) -> None:
    """Data opened with a file of the drawing settings lists the file, not its data."""
    (data,) = _files(tmp_path, "data/a.parquet")
    _draw_file(tmp_path / "graph.json", [data])
    recent = _recent(tmp_path)
    app = _App(_FakeWindow(), None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.drop(_drop(tmp_path / "graph.json"))
    app.stop()
    assert _listed(recent) == [("draw", [str((tmp_path / "graph.json").resolve())], False)]


def test_a_draw_file_whose_data_is_picked_again_is_recorded_alone(tmp_path: Path) -> None:
    """Other data picked for a file whose data is not found opens with it: the file alone is listed, and saving writes it."""
    (gone,) = _files(tmp_path, "gone.parquet")
    _draw_file(tmp_path / "graph.json", [gone])
    gone.unlink()
    (other,) = _files(tmp_path, "other.parquet")
    recent = _recent(tmp_path)
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.drop(_drop(tmp_path / "graph.json"))
    app.drop(_drop(other))
    try:
        assert _listed(recent) == [("draw", [str((tmp_path / "graph.json").resolve())], False)]
        content = build(SETTINGS, {}, [str(other)], False, None, "0.0.0")
        assert app.opened_draw_file() == str(tmp_path / "graph.json")
        assert app.save_draw_file(json.dumps(content), app.opened_draw_file())["saved"] == "graph.json"
        assert window.dialogs == []
    finally:
        app.stop()


def test_a_draw_file_saved_is_recorded(tmp_path: Path) -> None:
    """A file of the drawing settings saved is listed first; the input stays listed after it."""
    (data,) = _files(tmp_path, "data/sales.parquet")
    target = tmp_path / "mine.json"
    recent = _recent(tmp_path)
    window = _FakeWindow(chosen=[str(data)])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.choose("file", False)
    window._chosen = [str(target)]
    try:
        content = build(SETTINGS, {}, [str(data)], False, None, "0.0.0")
        assert app.save_draw_file(json.dumps(content), None)["saved"] == "mine.json"
    finally:
        app.stop()
    assert _listed(recent) == [
        ("draw", [str(target.resolve())], False),
        ("files", [str(data.resolve())], False),
    ]


def test_a_draw_file_not_saved_is_not_recorded(tmp_path: Path) -> None:
    """A save that fails lists nothing."""
    (data,) = _files(tmp_path, "data/sales.parquet")
    recent = _recent(tmp_path)
    window = _FakeWindow(chosen=[str(tmp_path / "missing" / "x.json")])
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    content = build(SETTINGS, {}, [str(data)], False, None, "0.0.0")
    assert "error" in app.save_draw_file(json.dumps(content), None)
    assert recent.entries() == []


def test_the_list_names_each_kind_of_item(tmp_path: Path) -> None:
    """Files are named as the title names them, a folder by its name with its subfolders, a file of the drawing settings by its name."""
    recent = _recent(tmp_path)
    recent.add("files", [str(tmp_path / "a.parquet"), str(tmp_path / "b.parquet"), str(tmp_path / "c.parquet")], False)
    recent.add("folder", [str(tmp_path / "lot42")], True)
    recent.add("folder", [str(tmp_path / "lot43")], False)
    recent.add("draw", [str(tmp_path / "lot42.ddviz.json")], False)
    app = _App(_FakeWindow(), None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    assert [e["name"] for e in app.recent()] == [
        "lot42.ddviz.json",
        "lot43",
        "lot42 (with subfolders)",
        "a.parquet and 2 more",
    ]
    app.clear_recent()
    assert app.recent() == []


def _item(kind: str, paths: list[Path], recursive: bool = False) -> dict:
    """Return an item of the recently opened list as a page sends it back."""
    return {"kind": kind, "paths": [str(p) for p in paths], "recursive": recursive, "name": "x"}


def test_an_item_opens_on_the_chooser(tmp_path: Path) -> None:
    """Pressed on the chooser, a folder item opens with its subfolders, as the folder dialog opens it."""
    data = tmp_path / "data"
    _files(data, "sub/a.parquet")
    recent = _recent(tmp_path)
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.open_recent(_item("folder", [data], True))
    try:
        assert _get(window.url)[:2] == [[str(data)], True]
    finally:
        app.stop()
    _covered_once(window)
    assert recent.last_recursive() is False


def test_a_draw_item_opens_its_data_on_the_chooser(tmp_path: Path) -> None:
    """Pressed on the chooser, a file of the drawing settings opens its data with them."""
    (data,) = _files(tmp_path, "data/a.parquet")
    content = _draw_file(tmp_path / "graph.json", [data])
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.open_recent(_item("draw", [tmp_path / "graph.json"]))
    try:
        assert _initial_draw(window) == content
    finally:
        app.stop()


def test_an_item_not_found_on_the_chooser_tells_which_paths_and_is_marked(tmp_path: Path) -> None:
    """An item with a path gone opens nothing: the chooser names the paths not found, and the item is marked until it opens again."""
    (a,) = _files(tmp_path, "a.parquet")
    gone = tmp_path / "gone.parquet"
    recent = _recent(tmp_path)
    recent.add("files", [str(a), str(gone)], False)
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.open_recent(_item("files", [a, gone]))
    assert window.url is None
    assert window.scripts == [_error(f'"a.parquet and 1 more" was not found: {gone}.')]
    assert [e["missing"] for e in app.recent()] == [True]
    gone.touch()
    app.open_recent(_item("files", [a, gone]))
    try:
        assert window.url is not None
    finally:
        app.stop()
    assert [e["missing"] for e in app.recent()] == [False]


def test_a_draw_item_not_found_is_marked(tmp_path: Path) -> None:
    """A file of the drawing settings gone is not found, whatever its data."""
    gone = tmp_path / "graph.json"
    recent = _recent(tmp_path)
    recent.add("draw", [str(gone)], False)
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), recent)
    app.open_recent(_item("draw", [gone]))
    assert window.scripts == [_error(f'"graph.json" was not found: {gone}.')]
    assert [e["missing"] for e in recent.entries()] == [True]


def _serving(tmp_path: Path, chosen: list[str] | None = None) -> tuple[_FakeWindow, _App, RecentFiles]:
    """Return a window showing the graph of a folder `first`, its app and its list; the OS dialog answers `chosen`."""
    first = tmp_path / "first"
    _files(first, "a.parquet")
    window = _FakeWindow(chosen=chosen)
    recent = _recent(tmp_path)
    app = _App(window, [str(first)], False, _recording(window.log), input_label, has_parquet_files, DrawFileIO(), recent)
    app.start()
    return window, app, recent


def _still_serving(window: _FakeWindow) -> None:
    """Assert that the graph shown first is still there: no closing page, its server answers."""
    assert [kind for kind, *_ in window.log] == ["url"]
    assert _get(window.url)[0][0].endswith("first")


def test_a_dialog_closed_on_the_graph_keeps_the_graph(tmp_path: Path) -> None:
    """`Open files…` and `Open folder…` whose dialog is closed answer None and leave the graph."""
    window, app, _ = _serving(tmp_path)
    try:
        assert app.pick_open("file", None) is None
        assert app.pick_open("folder", None) is None
        app.open_picked()
        _still_serving(window)
    finally:
        app.stop()


def test_a_pick_not_confirmed_keeps_the_graph(tmp_path: Path) -> None:
    """Files picked and then cancelled (`forget_picked`) leave the graph; `open_picked` then opens nothing."""
    (other,) = _files(tmp_path, "other.parquet")
    window, app, _ = _serving(tmp_path, [str(other)])
    try:
        assert app.pick_open("file", None) == {
            "confirm": "This discards all tabs and opens other.parquet."
        }
        app.forget_picked()
        app.open_picked()
        _still_serving(window)
    finally:
        app.stop()


@pytest.mark.parametrize(
    "case", ["empty-folder", "broken-json", "json-with-parquet", "missing-item"]
)
def test_what_cannot_open_is_refused_before_leaving_the_graph(tmp_path: Path, case: str) -> None:
    """A folder without Parquet files, a file of the drawing settings that cannot be read, one with other files, and an item not found tell why and leave the graph."""
    empty = tmp_path / "empty"
    empty.mkdir()
    broken, data = _files(tmp_path, "broken.json", "data.parquet")
    broken.write_text("{", encoding="utf-8")
    gone = tmp_path / "gone"
    chosen = {
        "empty-folder": [str(empty)],
        "broken-json": [str(broken)],
        "json-with-parquet": [str(broken), str(data)],
        "missing-item": None,
    }[case]
    window, app, recent = _serving(tmp_path, chosen)
    try:
        if case == "empty-folder":
            assert app.pick_open("folder", None) == {"error": no_parquet_message(str(empty), False)}
        elif case == "missing-item":
            recent.add("folder", [str(gone)], True)
            found = app.pick_recent(_item("folder", [gone], True), None)
            assert found == {"error": f'"gone (with subfolders)" was not found: {gone}.'}
            assert [e["missing"] for e in recent.entries() if e["paths"] == [str(gone)]] == [True]
        elif case == "json-with-parquet":
            assert app.pick_open("file", None) == {"error": CHOOSE_ONE_DRAW_FILE}
        else:
            assert app.pick_open("file", None)["error"].startswith("Could not read the drawing settings file")
        app.open_picked()
        _still_serving(window)
        assert window.scripts == []
    finally:
        app.stop()


def test_confirmed_the_graph_closes_and_the_pick_opens(tmp_path: Path) -> None:
    """Once confirmed, the graph's server stops as with `New`, and the files picked open from the chooser on a new server."""
    (other,) = _files(tmp_path, "other.parquet")
    window, app, recent = _serving(tmp_path, [str(other)])
    first = window.url
    try:
        assert "confirm" in app.pick_open("file", None)
        app.open_picked()
        assert [entry[0] for entry in window.log] == ["url", "html", "shutdown", "html", "url"]
        assert window.log[1:4] == [("html", CLOSING), ("shutdown", [str(tmp_path / "first")]), ("html", CHOOSER)]
        assert window.url != first
        assert _get(window.url)[0] == [str(other)]
        assert window.title == "ddviz - other.parquet"
        assert window.scripts == [OPENING_SCRIPT]
    finally:
        app.stop()
    assert _listed(recent)[0] == ("files", [str(other.resolve())], False)


@pytest.mark.parametrize("last", [True, False], ids=["subfolders", "folder"])
def test_open_folder_on_the_graph_reads_subfolders_as_last_chosen(tmp_path: Path, last: bool) -> None:
    """The graph's `Open folder…` reads the subfolders as the chooser's last `Open folder…` did, and says so in its question."""
    data = tmp_path / "lot42"
    _files(data, "a.parquet", "sub/b.parquet")
    window, app, recent = _serving(tmp_path, [str(data)])
    recent.set_last_recursive(last)
    try:
        found = app.pick_open("folder", None)
        which = "with" if last else "without"
        assert found == {
            "confirm": f"This discards all tabs and opens lot42 ({which} subfolders)."
        }
        app.open_picked()
        assert _get(window.url)[:2] == [[str(data)], last]
    finally:
        app.stop()
    assert recent.last_recursive() is last


def test_a_recent_item_opens_from_the_graph(tmp_path: Path) -> None:
    """An item of the list opens from the graph once confirmed, with its subfolders."""
    data = tmp_path / "lot42"
    _files(data, "sub/a.parquet")
    window, app, _ = _serving(tmp_path)
    try:
        assert app.pick_recent(_item("folder", [data], True), None) == {
            "confirm": "This discards all tabs and opens lot42 (with subfolders)."
        }
        app.open_picked()
        assert _get(window.url)[:2] == [[str(data)], True]
    finally:
        app.stop()


def test_a_draw_file_whose_data_is_gone_asks_for_it_on_the_chooser(tmp_path: Path) -> None:
    """A file of the drawing settings opened from the graph without its data leaves the graph for the chooser, which asks for the data."""
    (gone,) = _files(tmp_path, "gone.parquet")
    _draw_file(tmp_path / "graph.json", [gone])
    gone.unlink()
    window, app, _ = _serving(tmp_path, [str(tmp_path / "graph.json")])
    try:
        assert app.pick_open("file", None) == {
            "confirm": "This discards all tabs and opens graph.json."
        }
        app.open_picked()
        assert window.log[-1] == ("html", CHOOSER)
        text = f'Data for the drawing settings "graph.json" was not found: {gone}. Choose the data.'
        assert window.scripts == [f"window.ddvizPendingDraw({json.dumps(text)})"]
    finally:
        app.stop()


def test_open_picked_through_the_api_runs_once_the_call_is_answered(tmp_path: Path) -> None:
    """As `new`, the graph's page gets the answer of `open_picked` before its server stops."""
    (other,) = _files(tmp_path, "other.parquet")
    window, app, _ = _serving(tmp_path, [str(other)])
    api = _Api(None)
    api.app = app
    first = window.url
    try:
        assert "confirm" in api.pick_open("file", None)
        assert _answered(window, api.open_picked) == first
        deadline = time.monotonic() + 10
        while window.url == first:
            assert time.monotonic() < deadline, "the picked input did not open"
            time.sleep(0.01)
        assert _get(window.url)[0] == [str(other)]
    finally:
        app.stop()


def _opened_with_draw_file(tmp_path: Path) -> tuple[_FakeWindow, _App, dict, Path]:
    """Return a window showing data opened with `graph.json` in `drawn`, its app, the content to save, and the file."""
    (data,) = _files(tmp_path, "data/sales.parquet")
    json_path = tmp_path / "drawn" / "graph.json"
    json_path.parent.mkdir()
    _draw_file(json_path, [data])
    window = _FakeWindow()
    app = _App(window, None, False, _hello, input_label, has_parquet_files, DrawFileIO(), _recent(tmp_path))
    app.drop(_drop(json_path))
    content = build(SETTINGS, {"a": "numeric"}, [str(data)], False, None, "0.0.0")
    return window, app, content, json_path


def test_save_overwrites_the_draw_file_opened_without_asking(tmp_path: Path) -> None:
    """The file the data opened with is the first tab's (`opened_draw_file`); `Save drawing settings` writes it without a dialog, with the paths from it again."""
    window, app, content, json_path = _opened_with_draw_file(tmp_path)
    try:
        assert app.opened_draw_file() == str(json_path)
        content["settings"]["zones"]["encoding"]["x"] = ["changed"]
        assert app.save_draw_file(json.dumps(content), app.opened_draw_file()) == {
            "saved": "graph.json",
            "path": str(json_path),
        }
        assert window.dialogs == []
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        assert saved["settings"]["zones"]["encoding"]["x"] == ["changed"]
        assert saved["source"]["relative"] == [str(Path("..") / "data" / "sales.parquet")]
    finally:
        app.stop()


def test_each_tab_saves_to_its_own_file(tmp_path: Path) -> None:
    """The window writes the file of the tab saved, whichever the data opened with: a tab without one asks where."""
    window, app, content, _ = _opened_with_draw_file(tmp_path)
    other = tmp_path / "other.json"
    other.write_text("{}", encoding="utf-8")
    try:
        assert app.save_draw_file(json.dumps(content), str(other)) == {"saved": "other.json", "path": str(other)}
        assert json.loads(other.read_text(encoding="utf-8"))["settings"] == content["settings"]
        assert window.dialogs == []
        window._chosen = None
        assert app.save_draw_file(json.dumps(content), None) is None
        assert window.dialogs == [(webview.FileDialog.SAVE, False)]
    finally:
        app.stop()


def test_save_as_starts_at_the_tab_file_and_answers_the_file_saved(tmp_path: Path) -> None:
    """`Save drawing settings as…` asks, starting at the tab's file; it answers the file saved, which the tab's `Save` writes next without asking."""
    other = tmp_path / "other.json"
    asked: list[dict] = []

    window, app, content, json_path = _opened_with_draw_file(tmp_path)

    def dialog(*args: object, **kwargs: object) -> list[str] | None:
        asked.append(kwargs)
        return _FakeWindow.create_file_dialog(window, *args, **kwargs)

    window.create_file_dialog = dialog
    window._chosen = [str(other)]
    try:
        saved = app.save_draw_file_as(json.dumps(content), str(json_path))
        assert saved == {"saved": "other.json", "path": str(other)}
        assert asked[0]["directory"] == str(json_path.parent)
        assert asked[0]["save_filename"] == "graph.json"
        assert app.save_draw_file(json.dumps(content), saved["path"])["saved"] == "other.json"
        assert len(asked) == 1
    finally:
        app.stop()


def test_new_forgets_the_draw_file(tmp_path: Path) -> None:
    """After `New`, data opened without a file of the drawing settings has none for its first tab."""
    window, app, _, _ = _opened_with_draw_file(tmp_path)
    (other,) = _files(tmp_path, "more/other.parquet")
    try:
        app.new()
        window._chosen = [str(other)]
        app.choose("file", False)
        assert app.opened_draw_file() is None
    finally:
        app.stop()


def test_data_opened_without_a_draw_file_has_none(tmp_path: Path) -> None:
    """Data opened from the graph without a file of the drawing settings forgets the file the graph opened with."""
    window, app, _, _ = _opened_with_draw_file(tmp_path)
    (other,) = _files(tmp_path, "more/other.parquet")
    window._chosen = [str(other)]
    try:
        assert "confirm" in app.pick_open("file", None)
        app.open_picked()
        assert app.opened_draw_file() is None
    finally:
        app.stop()


# ---- a file of the drawing settings opened from the graph in a new tab (Issue #765) ----

TRANSFORM = {"kind": "transform", "column": "a", "expr": 'pl.col("a") * 2'}
CONDITION = {"kind": "condition", "column": "a", "op": "ge", "value": 1.0, "labels": [">= 1", "< 1"], "name": "a_ge_1"}


def _here(first: Path, *, full: bool = False, **source: object) -> dict:
    """Return what the graph's page tells the window when it opens a file: its data, the folder `first` (as ``GET /api/draw-file/source`` answers, with `source` replaced), and whether the tabs are full."""
    now = {"paths": [str(first)], "recursive": False, "join": None, "flags": [], **source}
    return {"source": now, "full": full}


def _graph_file(tmp_path: Path, name: str = "graph.ddviz.json", **source: object) -> Path:
    """Write a file of the drawing settings of the graph's folder `first` (`_serving`), with `source` replaced; return it."""
    json_path = tmp_path / "saved" / name
    json_path.parent.mkdir(exist_ok=True)
    content = _draw_file(json_path, [tmp_path / "first"])
    content["source"].update(source)
    json_path.write_text(json.dumps(content), encoding="utf-8")
    return json_path


def test_a_draw_file_of_the_same_data_opens_in_a_new_tab(tmp_path: Path) -> None:
    """A file of the graph's data opens in a new tab without asking: its settings, the flags the graph lacks, the tab's name and file; the graph stays, and the file is listed first."""
    flags = [TRANSFORM, CONDITION]
    json_path = _graph_file(tmp_path, flags=flags)
    window, app, recent = _serving(tmp_path, [str(json_path)])
    try:
        found = app.pick_open("file", _here(tmp_path / "first", flags=[TRANSFORM]))
        assert found == {
            "tab": {
                "settings": SETTINGS,
                "columns": {"a": "numeric"},
                "flags": [CONDITION],
                "name": "graph",
                "path": str(json_path),
                "file": "graph.ddviz.json",
            }
        }
        app.open_picked()
        _still_serving(window)
        assert _listed(recent)[0] == ("draw", [str(json_path.resolve())], False)
        # An item of the list opens alike.
        assert "tab" in app.pick_recent(_item("draw", [json_path]), _here(tmp_path / "first", flags=flags))
    finally:
        app.stop()


def test_a_draw_file_of_the_same_data_at_the_limit_of_tabs_is_refused(tmp_path: Path) -> None:
    """At the limit of the tabs, a file of the graph's data does not open: the graph stays, and nothing is listed."""
    json_path = _graph_file(tmp_path)
    window, app, recent = _serving(tmp_path, [str(json_path)])
    listed = _listed(recent)
    try:
        assert app.pick_open("file", _here(tmp_path / "first", full=True)) == {
            "error": 'Close a tab first to open "graph.ddviz.json".'
        }
        app.open_picked()
        _still_serving(window)
        assert _listed(recent) == listed
    finally:
        app.stop()


def test_a_draw_file_of_other_data_discards_every_tab(tmp_path: Path) -> None:
    """A file of other data asks before leaving every tab; confirmed, it opens from the chooser."""
    (other,) = _files(tmp_path, "other/b.parquet")
    json_path = tmp_path / "saved" / "graph.json"
    json_path.parent.mkdir()
    _draw_file(json_path, [other])
    window, app, _ = _serving(tmp_path, [str(json_path)])
    try:
        assert app.pick_open("file", _here(tmp_path / "first")) == {
            "confirm": "This discards all tabs and opens graph.json."
        }
        app.open_picked()
        assert _get(window.url)[0] == [str(other)]
    finally:
        app.stop()


JOIN = {
    "paths": [],
    "recursive": False,
    "kind": "key",
    "keys": [{"left": "id", "right": "id"}],
    "columns": None,
    "same_names": "skip_equal",
}


@pytest.mark.parametrize(
    ("case", "same"),
    [
        ("same", True),
        ("subfolders", False),
        ("other-paths", False),
        ("joined-both", True),
        ("joined-file-only", False),
        ("joined-graph-only", False),
        ("join-other-paths", False),
        ("join-other-kind", False),
        ("join-other-keys", False),
        ("join-other-columns", False),
        ("join-other-same-names", False),
        ("same-transforms", True),
        ("other-transforms", False),
        ("transforms-in-other-order", False),
        ("transform-the-graph-lacks", False),
        ("flag-the-graph-lacks", True),
        ("flag-of-the-same-name-and-definition", True),
        ("flag-of-the-same-name-and-another-definition", False),
    ],
)
def test_the_same_data_is_told_by_four_conditions(tmp_path: Path, case: str, same: bool) -> None:
    """A file opens in a new tab only when its inputs and subfolders, its join, its transformations in order, and the flags of the same name are the graph's (`same_data`)."""
    first = tmp_path / "first"
    (right, other) = _files(tmp_path, "right/r.parquet", "right/s.parquet")
    join = {**JOIN, "paths": [str(right)]}
    # The file keeps the join's paths from it too (null: none).
    file_join = {**join, "relative": None}
    transforms = [TRANSFORM, {**TRANSFORM, "column": "b"}]
    other_condition = {**CONDITION, "value": 2.0}
    file_source, graph_source = {
        "same": ({}, {}),
        "subfolders": ({}, {"recursive": True}),
        "other-paths": ({}, {"paths": [str(first), str(other)]}),
        "joined-both": ({"join": file_join}, {"join": join}),
        "joined-file-only": ({"join": file_join}, {}),
        "joined-graph-only": ({}, {"join": join}),
        "join-other-paths": ({"join": file_join}, {"join": {**join, "paths": [str(other)]}}),
        "join-other-kind": ({"join": file_join}, {"join": {**join, "kind": "rows", "keys": []}}),
        "join-other-keys": ({"join": file_join}, {"join": {**join, "keys": [{"left": "id", "right": "key"}]}}),
        "join-other-columns": ({"join": file_join}, {"join": {**join, "columns": ["v"], "same_names": None}}),
        "join-other-same-names": ({"join": file_join}, {"join": {**join, "same_names": "skip"}}),
        "same-transforms": ({"flags": transforms}, {"flags": transforms}),
        "other-transforms": ({"flags": transforms[:1]}, {"flags": transforms[1:]}),
        "transforms-in-other-order": ({"flags": transforms}, {"flags": transforms[::-1]}),
        "transform-the-graph-lacks": ({"flags": transforms}, {"flags": transforms[:1]}),
        "flag-the-graph-lacks": ({"flags": [CONDITION]}, {}),
        "flag-of-the-same-name-and-definition": ({"flags": [CONDITION]}, {"flags": [CONDITION]}),
        "flag-of-the-same-name-and-another-definition": ({"flags": [CONDITION]}, {"flags": [other_condition]}),
    }[case]
    json_path = _graph_file(tmp_path, **file_source)
    _, app, _ = _serving(tmp_path, [str(json_path)])
    try:
        found = app.pick_open("file", _here(first, **graph_source))
        assert ("tab" in found) is same
        assert ("confirm" in found) is not same
    finally:
        app.stop()


def test_a_draw_file_tab_is_named_after_the_file() -> None:
    """The tab is named after the file without ``.ddviz.json``, else ``.json``, in any case."""
    assert tab_name(Path("C:/g/sales by lot.ddviz.json")) == "sales by lot"
    assert tab_name(Path("C:/g/sales.JSON")) == "sales"
    assert tab_name(Path("C:/g/sales.DDVIZ.json")) == "sales"
    assert tab_name(Path("C:/g/.ddviz.json")) == ".ddviz.json"
