"""Tells WebView2 to use less memory while the window is minimized (Issue #762).

While the window is minimized nobody looks at the page, so WebView2's
``MemoryUsageTargetLevel`` is ``Low`` then, and ``Normal`` again once the
window is restored or maximized. Measured, ``Low`` gave back most of the
memory of the GPU process and paged out the working set, and the first pan
after ``Normal`` again was as fast as before (``docs/spec/architecture.md``).

pywebview raises ``minimized``, ``restored`` and ``maximized`` each in a
thread of its own, so two of them in quick succession may reach the UI
thread in either order. The level is therefore taken from the window's state
on the UI thread, not from the event that asked for it.
"""

from __future__ import annotations

import logging

from ddviz.desktop.webview2 import on_ui

_log = logging.getLogger(__name__)


class MemoryLevel:
    """Keeps WebView2's memory usage target ``Low`` while the window is minimized, ``Normal`` otherwise.

    Before WebView2 is ready, nothing is set. The first failure (a runtime
    without the property, or a window that cannot be reached) is logged and
    nothing is set from then on; the window keeps working.
    """

    def __init__(self) -> None:
        self._window = None
        self._failed = False

    def attach(self, window: object) -> None:
        """Follow the window's minimizing and restoring.

        Parameters
        ----------
        window : webview.Window
            The window, not started yet.
        """
        self._window = window
        window.events.minimized += self._changed
        window.events.restored += self._changed
        window.events.maximized += self._changed

    def _changed(self) -> None:
        """Set the level for the window's state on the UI thread; pywebview calls this in a thread of its own."""
        if self._failed:
            return
        if not on_ui(self._window, self._set_once, _log, "cannot set the memory usage target of WebView2"):
            self._failed = True

    def _set_once(self) -> None:
        """Set the level unless a setting failed before; on the UI thread, which runs the calls one at a time.

        Events in threads of their own may both pass the check of `_changed`
        before the first one fails; this check, on the UI thread, keeps the
        later one from trying again.
        """
        if self._failed:
            return
        try:
            self._set()
        except Exception:
            self._failed = True
            raise

    def _set(self) -> None:
        """Set the level for the window's state, unless WebView2 is not ready yet; on the UI thread."""
        from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel
        from System.Windows.Forms import FormWindowState

        form = self._window.native
        core = form.browser.webview.CoreWebView2
        if core is None:
            return
        minimized = form.WindowState == FormWindowState.Minimized
        core.MemoryUsageTargetLevel = (
            CoreWebView2MemoryUsageTargetLevel.Low if minimized else CoreWebView2MemoryUsageTargetLevel.Normal
        )
