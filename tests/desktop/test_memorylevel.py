"""Tests of the memory usage target of WebView2 while minimized, with fakes of pywebview's, WinForms' and WebView2's objects."""

from __future__ import annotations

import logging
import sys
import threading
import types
from collections.abc import Callable
from typing import Self

import pytest

from ddviz.desktop.memorylevel import MemoryLevel


class _Event:
    """A pywebview event: handlers are added with ``+=``."""

    def __init__(self) -> None:
        self.handlers: list[Callable[[], None]] = []

    def __iadd__(self, handler: Callable[[], None]) -> Self:
        self.handlers.append(handler)
        return self

    def set(self) -> None:
        for handler in self.handlers:
            handler()


class _Events:
    def __init__(self) -> None:
        self.minimized = _Event()
        self.restored = _Event()
        self.maximized = _Event()


class _Core:
    """A ``CoreWebView2`` that counts the tries to set the level and records the levels set; only on the UI thread."""

    def __init__(self, form: _Form, error: Exception | None = None) -> None:
        self._form = form
        self._error = error
        self.tries = 0
        self.levels: list[str] = []

    @property
    def MemoryUsageTargetLevel(self) -> str:
        return self.levels[-1]

    @MemoryUsageTargetLevel.setter
    def MemoryUsageTargetLevel(self, level: str) -> None:
        assert self._form.on_ui, "set off the UI thread"
        self.tries += 1
        if self._error is not None:
            raise self._error
        self.levels.append(level)


class _Form:
    """A WinForms form whose ``Invoke`` runs the action as on its UI thread."""

    def __init__(self) -> None:
        self.WindowState = "Normal"
        self.on_ui = False
        self.browser = types.SimpleNamespace(webview=types.SimpleNamespace(CoreWebView2=None))

    def Invoke(self, action: Callable[[], None]) -> None:
        self.on_ui = True
        try:
            action()
        finally:
            self.on_ui = False


class _Call:
    def __init__(self, action: Callable[[], None]) -> None:
        self.action = action
        self.done = threading.Event()
        self.error: Exception | None = None


class _QueuedForm(_Form):
    """A form whose ``Invoke`` waits until the test, as the UI thread, runs the queued actions one at a time."""

    def __init__(self) -> None:
        super().__init__()
        self._queued = threading.Condition()
        self._calls: list[_Call] = []

    def Invoke(self, action: Callable[[], None]) -> None:
        call = _Call(action)
        with self._queued:
            self._calls.append(call)
            self._queued.notify_all()
        call.done.wait()
        if call.error is not None:
            raise call.error

    def run(self, count: int) -> None:
        """Wait until `count` actions are queued, then run them in order, passing what they raise to their callers."""
        with self._queued:
            assert self._queued.wait_for(lambda: len(self._calls) == count, timeout=10)
        for call in self._calls:
            try:
                super().Invoke(call.action)
            except RuntimeError as error:  # the fake core's failure, raised to the caller as .NET's Invoke does
                call.error = error
            call.done.set()


class _Window:
    def __init__(self, form: _Form) -> None:
        self.events = _Events()
        self.native = form


@pytest.fixture(autouse=True)
def _dotnet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the .NET namespaces that pythonnet gives the window, as plain modules."""
    system = types.ModuleType("System")
    system.Action = lambda action: action
    forms = types.ModuleType("System.Windows.Forms")
    forms.FormWindowState = types.SimpleNamespace(Normal="Normal", Minimized="Minimized", Maximized="Maximized")
    core = types.ModuleType("Microsoft.Web.WebView2.Core")
    core.CoreWebView2MemoryUsageTargetLevel = types.SimpleNamespace(Normal="Normal", Low="Low")
    monkeypatch.setitem(sys.modules, "System", system)
    monkeypatch.setitem(sys.modules, "System.Windows.Forms", forms)
    monkeypatch.setitem(sys.modules, "Microsoft.Web.WebView2.Core", core)


def _window(error: Exception | None = None, form: _Form | None = None) -> tuple[_Window, _Core]:
    window = _Window(form or _Form())
    core = _Core(window.native, error)
    window.native.browser.webview.CoreWebView2 = core
    MemoryLevel().attach(window)
    return window, core


def _resize(window: _Window, state: str, event: _Event) -> None:
    """Change the window's state, then raise its event, as pywebview's ``on_resize`` does."""
    window.native.WindowState = state
    event.set()


def test_minimized_is_low_and_restored_is_normal() -> None:
    """Minimizing sets Low; restoring to the normal size sets Normal again."""
    window, core = _window()

    _resize(window, "Minimized", window.events.minimized)
    assert core.levels == ["Low"]
    _resize(window, "Normal", window.events.restored)
    assert core.levels == ["Low", "Normal"]


def test_minimized_is_low_and_maximized_is_normal() -> None:
    """Restoring a minimized window to maximized sets Normal again (pywebview raises no ``restored`` then)."""
    window, core = _window()

    _resize(window, "Minimized", window.events.minimized)
    _resize(window, "Maximized", window.events.maximized)

    assert core.levels == ["Low", "Normal"]


def test_events_out_of_order_follow_the_window() -> None:
    """A late ``minimized`` after the window was restored keeps Normal: the level follows the window's state."""
    window, core = _window()

    window.native.WindowState = "Normal"
    window.events.minimized.set()

    assert core.levels == ["Normal"]


def test_nothing_is_set_before_webview2_is_ready(caplog: pytest.LogCaptureFixture) -> None:
    """Without a ``CoreWebView2`` yet, the events set nothing and log nothing."""
    window = _Window(_Form())
    MemoryLevel().attach(window)

    with caplog.at_level(logging.DEBUG):
        _resize(window, "Minimized", window.events.minimized)
        _resize(window, "Normal", window.events.restored)

    assert caplog.records == []


def test_a_failure_is_logged_once_and_not_tried_again(caplog: pytest.LogCaptureFixture) -> None:
    """A runtime without the property: the first failure is logged, and nothing is tried after it."""
    window, core = _window(RuntimeError("no MemoryUsageTargetLevel"))

    with caplog.at_level(logging.DEBUG):
        _resize(window, "Minimized", window.events.minimized)
        _resize(window, "Minimized", window.events.minimized)

    assert [r.levelname for r in caplog.records] == ["ERROR"]
    assert caplog.records[0].exc_info is not None
    assert core.tries == 1


def test_overlapping_events_try_a_failing_setting_once(caplog: pytest.LogCaptureFixture) -> None:
    """Two events that both reach the UI thread before the first fails: the setting is tried and logged once.

    pywebview raises each event in a thread of its own, so both may pass the
    check of an earlier failure before the UI thread runs either.
    """
    form = _QueuedForm()
    window, core = _window(RuntimeError("no MemoryUsageTargetLevel"), form)
    form.WindowState = "Minimized"
    threads = [threading.Thread(target=window.events.minimized.set, daemon=True) for _ in range(2)]

    with caplog.at_level(logging.DEBUG):
        for thread in threads:
            thread.start()
        form.run(2)
        for thread in threads:
            thread.join(10)

    assert not any(thread.is_alive() for thread in threads)
    assert [r.levelname for r in caplog.records] == ["ERROR"]
    assert core.tries == 1
