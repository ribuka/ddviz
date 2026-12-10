"""Tests of the Viewer's window without opening one: the run's log, the start screen's dialogs, the toolbar's calls and the menu's."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import sys
import threading
import time
import urllib.request
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import ClassVar

import pytest
import webview
from fastapi import FastAPI

from ddcommon.desktop.runlog import app_data_dir
from ddviewer.desktop import association, launch, window
from tests.ddviewer.desktop.conftest import FakeRegistry


class _FakeWindow:
    """A window whose dialogs return `chosen` and which records the scripts run in its page."""

    def __init__(self, chosen: list[str] | None) -> None:
        self.chosen = chosen
        self.dialogs: list[tuple] = []
        self.options: list[dict] = []
        self.scripts: list[str] = []
        self.title = ""
        self.urls: list[str] = []

    def create_file_dialog(
        self, kind: object, allow_multiple: bool = False, file_types: tuple = (), **options: str
    ) -> list[str] | None:
        self.dialogs.append((kind, allow_multiple, file_types))
        self.options.append(options)
        return self.chosen

    def evaluate_js(self, script: str) -> None:
        self.scripts.append(script)

    def load_url(self, url: str) -> None:
        self.urls.append(url)

    def destroy(self) -> None:
        raise AssertionError("the server stopped while the window was open")


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the datasets the window would open, instead of starting their servers."""
    paths: list[str] = []
    monkeypatch.setattr(window._App, "_open", lambda self, path: paths.append(path))
    return paths


def _app(chosen: list[str] | None, path: str | None = None, problem: str | None = None) -> window._App:
    """Return the window's app over a fake window, whose datasets have `problem`."""
    app = window._App(path, lambda *a: None, lambda p: problem, 1.0)
    app.window = _FakeWindow(chosen)
    return app


def test_without_a_dataset_the_start_screen_opens_no_dialog(opened: list[str]) -> None:
    """The start screen stays as it is: no dialog, nothing opened, nothing told."""
    app = _app(["D:/data/a.parquet"])
    app.start()
    assert (app.window.dialogs, opened, app.window.scripts) == ([], [], [])


def test_the_start_screen_opens_the_file_picked(opened: list[str]) -> None:
    """``Open file…`` asks for one Parquet file, and the one picked opens in this window."""
    app = _app(["D:/data/a.parquet"])
    app.choose("file")
    assert app.window.dialogs == [(webview.FileDialog.OPEN, False, window.FILE_TYPES)]
    assert opened == ["D:/data/a.parquet"]


def test_a_closed_dialog_stays_on_the_start_screen(opened: list[str]) -> None:
    """Nothing opens and nothing is told."""
    app = _app(None)
    app.choose("file")
    assert (opened, app.window.scripts) == ([], [])


def test_a_folder_that_cannot_be_opened_is_told_on_the_start_screen(opened: list[str]) -> None:
    """The folder dialog's pick without Parquet stays on the start screen with the message."""
    message = 'No .parquet files in "D:/empty" or its subfolders.'
    app = _app(["D:/empty"], problem=message)
    app.choose("folder")
    assert app.window.dialogs == [(webview.FileDialog.FOLDER, False, ())]
    assert opened == []
    assert app.window.scripts == [f"window.ddviewerMessage({json.dumps(message)})"]


def test_a_dataset_given_opens_without_a_dialog(opened: list[str]) -> None:
    """The command line's dataset opens at the start."""
    app = _app(["D:/other.parquet"], path="D:/data/a.parquet")
    app.start()
    assert (opened, app.window.dialogs) == (["D:/data/a.parquet"], [])


def _answered(fake: _FakeWindow, call: Callable[[], None]) -> list[str]:
    """Run `call` as pywebview runs a call from the page's JS API; return the URLs loaded when its result is handed back.

    pywebview hands the result to the page in the thread of the call, after
    the call returns.
    """
    loaded: list[list[str]] = []

    def bridge() -> None:
        call()
        loaded.append(list(fake.urls))

    thread = threading.Thread(target=bridge)
    thread.start()
    thread.join()
    return loaded[0]


def _loaded(fake: _FakeWindow) -> list[str]:
    """Wait until the window loads a URL, and return the URLs loaded."""
    deadline = time.monotonic() + 10
    while not fake.urls:
        assert time.monotonic() < deadline, "the window loaded no URL"
        time.sleep(0.01)
    return fake.urls


def _serving(chosen: list[str] | None, path: str | None = None) -> window._App:
    """Return the window's app over a fake window, whose datasets start a server of an empty app."""
    app = window._App(path, lambda *a: FastAPI(), lambda p: None, 0.2)
    app.window = _FakeWindow(chosen)
    return app


def test_the_file_picked_through_the_api_loads_once_the_call_is_answered(tmp_path: Path) -> None:
    """The start screen gets the result of `choose` before the dataset's page loads (Issue #609).

    Loaded earlier, the dataset's page would get the result in place of the
    start screen, and pywebview logs a `JavascriptException`.
    """
    app = _serving([str(tmp_path / "a.parquet")])
    try:
        assert _answered(app.window, lambda: window._Api(app).choose("file")) == []
        (url,) = _loaded(app.window)
        assert url.startswith(f"http://127.0.0.1:{app.port}/?token=")
    finally:
        app.stop()


def test_a_dataset_given_loads_its_page_at_once(tmp_path: Path) -> None:
    """The command line's dataset is no call from the JS API: its page loads in `start`."""
    app = _serving(None, path=str(tmp_path / "a.parquet"))
    try:
        app.start()
        (url,) = app.window.urls
        assert url.startswith(f"http://127.0.0.1:{app.port}/?token=")
    finally:
        app.stop()


def test_the_menu_opens_the_pick_in_a_new_viewer(monkeypatch: pytest.MonkeyPatch, opened: list[str]) -> None:
    """``Open folder…`` on the table's page starts another Viewer and keeps this one."""
    started: list[str] = []
    monkeypatch.setattr(launch, "open_viewer", started.append)
    app = _app(["D:/data/b"], path="D:/data/a.parquet")
    app.open_new("folder")
    assert started == ["D:/data/b"]
    assert opened == []


def test_a_closed_dialog_of_the_menu_starts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Closing the dialog opens no Viewer."""
    monkeypatch.setattr(launch, "open_viewer", lambda path: pytest.fail("started"))
    _app(None, path="D:/data/a.parquet").open_new("file")


@pytest.mark.parametrize(
    ("kind", "dialog"),
    [("file", (webview.FileDialog.OPEN, False, window.FILE_TYPES)), ("folder", (webview.FileDialog.FOLDER, False, ()))],
)
def test_the_join_dialog_gets_the_one_path_picked(opened: list[str], kind: str, dialog: tuple) -> None:
    """``Browse file…`` asks for one Parquet file, ``Browse folder…`` for a folder; the path picked comes back to the page and opens nothing (Issue #560)."""
    app = _app(["D:/data/joined"], path="D:/data/a.parquet")
    assert window._Api(app).choose_join(kind) == "D:/data/joined"
    assert app.window.dialogs == [dialog]
    assert opened == []


def test_a_closed_join_dialog_gives_none() -> None:
    """Closing the dialog gives the page no path."""
    assert window._Api(_app(None, path="D:/data/a.parquet")).choose_join("file") is None


def test_a_join_dialog_while_another_dialog_is_open_gives_none() -> None:
    """One dialog at a time: while another is open, none is shown and no path comes back."""
    app = _app(["D:/data/joined"], path="D:/data/a.parquet")
    app._choosing.acquire()
    assert window._Api(app).choose_join("file") is None
    assert app.window.dialogs == []


def test_the_save_dialog_starts_at_the_field_s_path_and_gives_the_path_picked(opened: list[str]) -> None:
    """``Browse…`` of a save asks for one Parquet file in the OS's save dialog, starting at the folder and name of the field; the path picked comes back to the page and opens nothing (Issue #561)."""
    app = _app(["D:/out/b.parquet"], path="D:/data/a.parquet")
    assert window._Api(app).choose_save("D:/data/a_transformed.parquet") == "D:/out/b.parquet"
    assert app.window.dialogs == [(webview.FileDialog.SAVE, False, ("Parquet (*.parquet)",))]
    assert app.window.options == [{"directory": "D:/data", "save_filename": "a_transformed.parquet"}]
    assert opened == []


def test_a_closed_save_dialog_gives_none() -> None:
    """Closing the dialog gives the page no path."""
    assert window._Api(_app(None, path="D:/data/a.parquet")).choose_save("D:/data/a.parquet") is None


def test_a_save_dialog_while_another_dialog_is_open_gives_none() -> None:
    """One dialog at a time: while another is open, none is shown and no path comes back."""
    app = _app(["D:/out/b.parquet"], path="D:/data/a.parquet")
    app._choosing.acquire()
    assert window._Api(app).choose_save("D:/data/a.parquet") is None
    assert app.window.dialogs == []


def test_open_in_ddviz_opens_the_shown_dataset(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dataset the window shows goes to ddviz, with the Viewer's message box for its failure."""
    calls: list[tuple] = []
    monkeypatch.setattr(launch, "open_in_ddviz", lambda path, warn: calls.append((path, warn)))
    _app(None, path="D:/data/a.parquet").open_in_ddviz()
    assert calls == [("D:/data/a.parquet", window.show_warning)]


class _Log:
    """A run log that writes nothing and records its making."""

    made: ClassVar[list[tuple]] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        _Log.made.append((args, kwargs))

    def start(self) -> bool:
        return False

    def close(self) -> None:
        pass


@pytest.fixture
def no_window(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[window._App]:
    """Replace the runtime's choice, the run log and the window; return the apps the window would show."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(window, "choose_runtime", lambda *a: "a runtime")
    monkeypatch.setattr(window, "RunLog", _Log)
    _Log.made = []
    shown: list[window._App] = []
    monkeypatch.setattr(window, "_run", lambda app: shown.append(app) or True)
    return shown


def test_the_log_is_named_after_the_process_and_keeps_20(no_window: list) -> None:
    r"""``%LOCALAPPDATA%\ddviewer\logs\ddviewer-<pid>.log``, 20 logs kept, no running marker."""
    assert window.run_window("D:/a.parquet", lambda *a: None, lambda p: None, 1.0) == 0
    assert _Log.made == [((app_data_dir("ddviewer"), f"ddviewer-{os.getpid()}.log"), {"keep": 20, "marker": False})]
    assert [app.path for app in no_window] == ["D:/a.parquet"]


def test_no_runtime_ends_with_1_before_the_log(monkeypatch: pytest.MonkeyPatch, no_window: list) -> None:
    """Without a WebView2 runtime (the user was told), neither the log nor the window."""
    monkeypatch.setattr(window, "choose_runtime", lambda *a: None)
    assert window.run_window(None, lambda *a: None, lambda p: None, 1.0) == 1
    assert (_Log.made, no_window) == ([], [])


def test_a_failed_window_ends_with_1(monkeypatch: pytest.MonkeyPatch, no_window: list) -> None:
    """A server that failed makes the exit code 1."""
    monkeypatch.setattr(window, "_run", lambda app: False)
    assert window.run_window(None, lambda *a: None, lambda p: None, 1.0) == 1


def test_the_access_log_drops_the_token_of_the_first_url() -> None:
    """The query of a path goes, the rest of the record stays."""
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/?token=secret", "1.1", 303), None,
    )
    assert window.WithoutQuery().filter(record) is True
    assert record.getMessage() == '127.0.0.1:5000 - "GET / HTTP/1.1" 303'


def test_the_access_log_keeps_a_path_without_query() -> None:
    """A request of the table is logged as it is."""
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "POST", "/api/table/read", "1.1", 200), None,
    )
    window.WithoutQuery().filter(record)
    assert record.getMessage() == '127.0.0.1:5000 - "POST /api/table/read HTTP/1.1" 200'


def _hanging_app(started: threading.Event, shut_down: list[str]) -> FastAPI:
    """Return an app whose ``/slow`` never answers, as a request whose child computes; its shutdown is recorded."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        yield
        shut_down.append("app")

    app = FastAPI(lifespan=lifespan)

    @app.get("/slow")
    async def slow() -> None:
        started.set()
        await asyncio.Event().wait()

    return app


def _get(url: str) -> None:
    """Send a request whose answer does not matter: the cancelled one is a 500."""
    with contextlib.suppress(OSError):
        urllib.request.urlopen(url, timeout=30)


def test_closing_the_window_does_not_wait_for_a_running_request(tmp_path: Path) -> None:
    """The request is cancelled after the grace time and the app shuts down, which kills the children (``create_app``)."""
    started, shut_down = threading.Event(), []
    app = window._App(None, lambda *a: _hanging_app(started, shut_down), lambda p: None, 0.2)
    app.window = _FakeWindow(None)
    app._open(str(tmp_path / "a.parquet"))
    threading.Thread(target=_get, args=(f"http://127.0.0.1:{app.port}/slow",), daemon=True).start()
    assert started.wait(10)
    stopping = threading.Thread(target=app.stop, daemon=True)
    stopping.start()
    stopping.join(10)
    assert not stopping.is_alive()
    assert shut_down == ["app"]


EXE = r"C:\a b\ddviz\ddviewer.exe"


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as ``ddviewer.exe`` at `EXE`."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", EXE)


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run outside the exe: ``sys.executable`` is python.exe."""
    monkeypatch.delattr(sys, "frozen", raising=False)


def _api(registry: FakeRegistry) -> window._Api:
    """Return the window's JS API over `registry`."""
    return window._Api(_app(None), lambda: registry)


def test_the_menu_associates_this_exe(frozen: None, registry: FakeRegistry, notified: list) -> None:
    """Associating writes the command of this exe and tells Explorer; then the item offers to remove it."""
    api = _api(registry)
    assert api.association_state() == {"unavailable": None, "associated": False, "other_choice": None}
    assert api.associate() == {"error": None, "other_choice": None}
    assert registry.read_value(r"Software\Classes\ddviewer.parquet\shell\open\command", "") == f'"{EXE}" "%1"'
    assert notified == ["changed"]
    assert api.association_state()["associated"] is True


def test_the_menu_tells_the_app_chosen_before(frozen: None, registry: FakeRegistry) -> None:
    """``UserChoice`` of another app comes back with the association."""
    registry.write_value(association.USER_CHOICE_KEY, "ProgId", "Other.Parquet")
    assert _api(registry).associate() == {"error": None, "other_choice": "Other.Parquet"}


def test_the_menu_removes_the_association(frozen: None, registry: FakeRegistry) -> None:
    """Removing leaves the registry as it was before associating."""
    before = registry.snapshot()
    api = _api(registry)
    api.associate()
    assert api.dissociate() == {"error": None}
    assert registry.snapshot() == before


def test_a_refused_write_comes_back_as_the_error(frozen: None, registry: FakeRegistry) -> None:
    """The OS's error is the page's to tell; the window goes on."""
    registry.refused = PermissionError(13, "Access is denied")
    assert _api(registry).associate() == {"error": "[Errno 13] Access is denied", "other_choice": None}


def test_in_development_the_menu_writes_nothing(development: None, registry: FakeRegistry, notified: list) -> None:
    """The item is off with the reason, and a call anyway changes nothing."""
    api = _api(registry)
    before = registry.snapshot()
    state = api.association_state()
    assert (state["associated"], state["unavailable"]) == (False, "Available only in ddviewer.exe")
    assert api.associate()["error"] == "Available only in ddviewer.exe"
    assert api.dissociate()["error"] == "Available only in ddviewer.exe"
    assert (registry.snapshot(), notified) == (before, [])


def test_the_start_screen_inlines_the_title_bar_and_its_menu() -> None:
    """The page without a server carries the row's script and style, the `…` menu's script and style, and mounts the menu in the window's row."""
    page = window.start_page()
    assert '<html lang="en" class="desktop">' in page
    assert "window.ddvizCaptionChanged = applyCaption;" in page
    assert "#titlebar {" in page
    assert "export function mountAppMenu" in page
    assert ".viewer-menu-message" in page
    assert 'mountAppMenu(document.getElementById("titlebar"), [' in page
    assert page.index("window.ddvizCaptionChanged") < page.index('<header id="titlebar">')
    assert "__" not in page.replace("__proto__", "")


def test_the_loading_screen_draws_the_title_bar_without_a_menu() -> None:
    """The row is there from the first page, with the title and no `…`."""
    page = window.loading_page()
    assert "window.ddvizCaptionChanged = applyCaption;" in page
    assert '<header id="titlebar"><span class="titlebar-title">ddviewer</span></header>' in page
    assert "titlebar-menu" not in page.split("</style>")[-1]
