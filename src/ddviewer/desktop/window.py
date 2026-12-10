"""The Viewer as a window: pywebview shows the UI server of one dataset, running in a thread of the same process.

One run shows one dataset. Without one given, the window shows the start
screen (`Open file…`, `Open folder…`); the dataset picked there opens in
this window. On the table's page, the `…` menu's `Open file…` and `Open
folder…` open the dataset picked in a new Viewer process, and `Open in
ddviz` opens the shown one in ddviz (`ddviewer.desktop.launch`). The `…`
menu of both screens (``static/app_menu.js``) has the item of the
``.parquet`` association (`ddviewer.desktop.association`). The pages call
the window only through `_Api`.

The pages draw the title bar's row, beside the OS's caption buttons
(`ddcommon.desktop.titlebar.TitleBar`), whose colors follow the OS's app
mode when the window opens (`ddviewer.desktop.theme`). The window's title
is ``ddviewer - <the dataset's absolute path>`` once a dataset opens.

The window starts as ddviz's does (`ddviz.desktop.window`): the WebView2
runtime picked by the same rule (`ddcommon.desktop.webview2_access`), nothing
reaching outside the app (`ddcommon.desktop.offline.OfflineGuard`, which also
gives WebView2 the app's browser arguments), no default context menu, the
splash closed once the window shows, and the run's log
(`ddcommon.desktop.runlog.RunLog`, one file per process).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import secrets
import socket
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

import uvicorn
import webview

from ddcommon.desktop.jsapi import after_this_thread
from ddcommon.desktop.offline import OfflineGuard
from ddcommon.desktop.ports import browsable_socket
from ddcommon.desktop.runlog import RunLog
from ddcommon.desktop.splash import close_splash
from ddcommon.desktop.titlebar import TitleBar, embedded_script, embedded_style
from ddcommon.desktop.webview2_access import choose_runtime
from ddviewer.desktop import association, launch, theme
from ddviewer.desktop.appdir import APP_NAME, app_dir, show_warning

_log = logging.getLogger(__name__)

#: The window's title on the start screen; with a dataset, ``ddviewer - <its absolute path>``.
TITLE = "ddviewer"
#: The kinds of files of the file dialogs.
FILE_TYPES = ("Parquet (*.parquet)", "All files (*.*)")
#: The kind of file of the dialog of a save (Issue #561).
SAVE_TYPES = ("Parquet (*.parquet)",)
#: How many of the logs of the Viewer's processes are kept, this run's among them.
KEPT_LOGS = 20
#: The Viewer's static files; the start screen inlines the colors', the `…`
#: menu's script and the result dialog's style, the loading screen the colors'.
STATIC = Path(__file__).parents[1] / "static"

# The colors are the variables of ``static/theme.css`` (Issue #575).
_STYLE = """html,body{height:100%}body{margin:0;display:flex;flex-direction:column;
font-family:system-ui,sans-serif;font-size:13px}
main{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px}
.buttons{display:flex;gap:12px}main button{font:inherit;padding:8px 16px}
#message{margin:0;min-height:1.2em;color:var(--viewer-danger)}"""
_THEME_CSS = "__THEME_CSS__"
_TITLEBAR_CSS = "__TITLEBAR_CSS__"
_MENU_CSS = "__MENU_CSS__"
_CAPTION_JS = "__CAPTION_JS__"
_MENU_JS = "__MENU_JS__"

# The title bar's row, as on the table's page (``static/index.html``),
# after the script that applies the caption's geometry.
_TITLEBAR = f"""<script>{_CAPTION_JS}</script><header id="titlebar">
<button type="button" class="titlebar-menu" title="Menu" aria-label="Menu" aria-haspopup="menu"
aria-expanded="false">…</button><span class="titlebar-title">{TITLE}</span></header>"""

# The start screen: its buttons and the `…` menu's `Open file…` and `Open
# folder…` ask `_Api.choose` for the dialog of a file or a folder;
# `window.ddviewerMessage` shows why a folder picked cannot be opened
# (`_App.choose`). The window shows it, so it is marked ``desktop``.
_START = f"""<!doctype html><html lang="en" class="desktop"><head><meta charset="utf-8">
<title>{TITLE}</title><style>{_THEME_CSS}</style><style>{_TITLEBAR_CSS}</style><style>{_STYLE}</style>
<style>{_MENU_CSS}</style></head><body>{_TITLEBAR}<main>
<div class="buttons"><button type="button" data-kind="file">Open file…</button>
<button type="button" data-kind="folder">Open folder…</button></div>
<p id="message" role="alert"></p></main><script>
const choose = (kind) => window.pywebview?.api.choose(kind);
for (const button of document.querySelectorAll("[data-kind]")) {{
  button.addEventListener("click", () => choose(button.dataset.kind));
}}
window.ddviewerMessage = (text) => {{ document.getElementById("message").textContent = text; }};
</script><script type="module">
{_MENU_JS}
mountAppMenu(document.getElementById("titlebar"), [
  {{ name: "open-file", text: "Open file…", windowOnly: true, open: () => choose("file") }},
  {{ name: "open-folder", text: "Open folder…", windowOnly: true, open: () => choose("folder") }},
  "separator",
  associationItem(),
]);
</script></body></html>"""

# Shown while the server of a dataset given on the command line starts: the
# title bar's row without its menu.
_LOADING = f"""<!doctype html><html lang="en" class="desktop"><head><meta charset="utf-8">
<title>{TITLE}</title><style>{_THEME_CSS}</style><style>{_TITLEBAR_CSS}</style><style>{_STYLE}</style></head>
<body><script>{_CAPTION_JS}</script><header id="titlebar"><span class="titlebar-title">{TITLE}</span></header>
<main>Opening…</main></body></html>"""

#: The server's access log, which the run's log records: the table's requests and their status.
ACCESS_LOGGER = "uvicorn.access"

#: Builds the UI server's app for a dataset, the token and the port.
MakeApp = Callable[[str, str, int], object]


class WithoutQuery(logging.Filter):
    """Drops the query from the paths of the server's access log: the first URL's query holds the run's token.

    uvicorn logs a request with the arguments ``(client, method, path with
    its query, HTTP version, status)``; the Viewer's routes take no query.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Cut the query off the record's path; keep every record.

        Parameters
        ----------
        record : logging.LogRecord
            A record of the access log.

        Returns
        -------
        bool
            True.
        """
        args = record.args
        if isinstance(args, tuple) and len(args) > 2 and isinstance(args[2], str):
            record.args = (*args[:2], args[2].split("?", 1)[0], *args[3:])
        return True


def _with_title_bar(html: str) -> str:
    """Inline the colors' style (``static/theme.css``) and the title bar's row (ddcommon's style and script) in a page without a server."""
    return (
        html.replace(_THEME_CSS, (STATIC / "theme.css").read_text(encoding="utf-8"), 1)
        .replace(_TITLEBAR_CSS, embedded_style(), 1)
        .replace(_CAPTION_JS, embedded_script(), 1)
    )


def start_page() -> str:
    """Return the start screen, with the colors' style, the title bar's row and the `…` menu's script and style inlined (the page has no server).

    Returns
    -------
    str
        The HTML.
    """
    css = (STATIC / "app_menu.css").read_text(encoding="utf-8")
    js = (STATIC / "app_menu.js").read_text(encoding="utf-8")
    return _with_title_bar(_START).replace(_MENU_CSS, css, 1).replace(_MENU_JS, js, 1)


def loading_page() -> str:
    """Return the page shown while the server of a dataset given on the command line starts, with the colors' style and the title bar's row inlined.

    Returns
    -------
    str
        The HTML.
    """
    return _with_title_bar(_LOADING)


def _dialog(window: webview.Window, kind: str) -> str | None:
    """Ask for one Parquet file (``kind`` ``"file"``) or a folder with the OS dialog; return it, or None when closed."""
    if kind == "folder":
        chosen = window.create_file_dialog(webview.FileDialog.FOLDER)
    else:
        chosen = window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=False, file_types=FILE_TYPES
        )
    return str(chosen[0]) if chosen else None


class _App:
    """Runs the UI server of the dataset in a thread and points the window at it.

    Parameters
    ----------
    path : str or None
        The dataset given on the command line, which can be opened; None for
        the start screen.
    make_app : callable
        Builds the UI server's app (`MakeApp`).
    check : callable
        Why a dataset cannot be opened, or None
        (`ddviewer.shared.dataset.open_problem`; the window does not import it).
    """

    def __init__(
        self,
        path: str | None,
        make_app: MakeApp,
        check: Callable[[str], str | None],
        shutdown_seconds: float,
    ) -> None:
        self.window: webview.Window | None = None
        self._path = path
        self._make_app = make_app
        self._check = check
        self._shutdown_seconds = shutdown_seconds
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._closing = False
        # Held once a dataset opens: the window shows one dataset.
        self._opened = threading.Lock()
        # One dialog at a time.
        self._choosing = threading.Lock()
        # Set in the thread of a call from the start screen's JS API
        # (`answering`): the dataset's page loads once that thread has ended.
        self._answering = threading.local()
        # The port of the dataset's server; the only one the window may
        # navigate to (`OfflineGuard`).
        self.port: int | None = None
        self.failed = False

    @property
    def path(self) -> str | None:
        """Return the dataset given or opened; None on the start screen until one opens."""
        return self._path

    def start(self) -> None:
        """Open the dataset given; without one, leave the start screen as it is, without a dialog.

        Runs in pywebview's thread once the window is shown.
        """
        if self._path is not None:
            self._open(self._path)

    @contextmanager
    def answering(self) -> Generator[None]:
        """Run a call from the start screen's JS API: a dataset it opens loads its page once this thread has ended.

        pywebview hands the call's result to the start screen in this thread
        after the call returns (`after_this_thread`); the dataset's page
        loaded before that would get the result in place of the start
        screen, which logs a `JavascriptException` (Issue #609).
        """
        self._answering.active = True
        try:
            yield
        finally:
            self._answering.active = False

    def choose(self, kind: str) -> None:
        """Ask for a dataset on the start screen and open it in this window.

        Parameters
        ----------
        kind : str
            ``"file"`` (one Parquet file) or ``"folder"``.

        A closed dialog leaves the start screen as it is; a dataset that
        cannot be opened tells why there and stays on it.
        """
        if self._opened.locked() or not self._choosing.acquire(blocking=False):
            return
        try:
            path = _dialog(self.window, kind)
            if path is None:
                return
            problem = self._check(path)
            if problem is not None:
                self.window.evaluate_js(f"window.ddviewerMessage({json.dumps(problem)})")
                return
            self._open(path)
        finally:
            self._choosing.release()

    def open_new(self, kind: str) -> None:
        """Ask for a dataset on the table's page and open it in a new Viewer process.

        Parameters
        ----------
        kind : str
            ``"file"`` or ``"folder"``.
        """
        if not self._choosing.acquire(blocking=False):
            return
        try:
            path = _dialog(self.window, kind)
        finally:
            self._choosing.release()
        if path is not None:
            launch.open_viewer(path)

    def choose_join(self, kind: str) -> str | None:
        """Ask for the joined table of a join on the table's page (Issue #560).

        Parameters
        ----------
        kind : str
            ``"file"`` (one Parquet file) or ``"folder"``.

        Returns
        -------
        str or None
            The path picked; None when the dialog was closed, or another
            dialog is open.
        """
        if not self._choosing.acquire(blocking=False):
            return None
        try:
            return _dialog(self.window, kind)
        finally:
            self._choosing.release()

    def choose_save(self, default: str) -> str | None:
        """Ask for the file a save writes on the table's page (Issue #561).

        The OS dialog asks before replacing a file that exists.

        Parameters
        ----------
        default : str
            The path in the dialog's field: its folder is where the dialog
            starts (when it exists) and its name the name offered.

        Returns
        -------
        str or None
            The path picked; None when the dialog was closed, or another
            dialog is open.
        """
        if not self._choosing.acquire(blocking=False):
            return None
        try:
            folder, name = os.path.split(default)
            chosen = self.window.create_file_dialog(
                webview.FileDialog.SAVE, directory=folder, save_filename=name, file_types=SAVE_TYPES
            )
        finally:
            self._choosing.release()
        return str(chosen[0]) if chosen else None

    def open_in_ddviz(self) -> None:
        """Open the shown dataset in ddviz, in a new process (`ddviewer.desktop.launch.open_in_ddviz`)."""
        if self._path is not None:
            launch.open_in_ddviz(self._path, show_warning)

    def _open(self, path: str) -> None:
        """Start the server for a dataset and show it in the window; only the first call does."""
        if not self._opened.acquire(blocking=False):
            return
        try:
            path = str(Path(path).resolve())
            self._path = path
            self.window.title = f"{TITLE} - {path}"
            sock = browsable_socket()
            port = sock.getsockname()[1]
            token = secrets.token_urlsafe(32)
            # The access log records the table's requests and their status.
            # On close, requests still running are cancelled after
            # `shutdown_seconds`, so the app's shutdown kills their children.
            config = uvicorn.Config(
                self._make_app(path, token, port),
                log_config=None,
                access_log=True,
                timeout_graceful_shutdown=self._shutdown_seconds,
            )
            server = uvicorn.Server(config)
            thread = threading.Thread(target=self._serve, args=(server, sock), name="server", daemon=True)
            self._server, self._thread = server, thread
            thread.start()
            while not server.started and thread.is_alive():
                thread.join(0.02)
            if server.started:
                _log.info("serving %s on port %d", path, port)
                self.port = port
                self._show(f"http://127.0.0.1:{port}/?token={token}")
        except Exception:  # noqa: BLE001 - logged; the run fails and the window closes
            _log.exception("failed to start")
            self.failed = True
            self.window.destroy()

    def _show(self, url: str) -> None:
        """Load the dataset's page at `url`; in a call from the start screen's JS API, once its thread has ended (`answering`).

        pywebview loads nothing in a window closed meanwhile.
        """
        if getattr(self._answering, "active", False):
            after_this_thread(lambda: self.window.load_url(url), "show")
        else:
            self.window.load_url(url)

    def _serve(self, server: uvicorn.Server, sock: socket.socket) -> None:
        """Run the server; when it ends without the window closing, close the window."""
        try:
            server.run(sockets=[sock])
        except BaseException:  # noqa: BLE001 - logged; the window closes below
            _log.exception("the server failed")
        finally:
            if not self._closing:
                _log.error("the server stopped by itself")
                self.failed = True
                self.window.destroy()

    def stop(self) -> None:
        """Stop the server after the window has closed."""
        self._closing = True
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join()


class _Api:
    """What the window's pages may call through pywebview's JS API, and nothing else of `_App`.

    The start screen calls `choose`; the table's page (``static/viewer.js``)
    calls `open_new` and `open_in_ddviz` from its `…` menu, and the dialog
    of a join (``static/join_dialog.js``) `choose_join`, and that of a save
    (``static/save_dialog.js``) `choose_save`. The `…` menu of both
    (``static/app_menu.js``) calls `association_state`, `associate` and
    `dissociate`, which write the registry only in ``ddviewer.exe``.

    Parameters
    ----------
    app : _App
        The window's app.
    registry : callable
        Returns the user's registry (`ddviewer.desktop.association.Registry`)
        for each call of the menu; a fake in the tests.
    """

    def __init__(
        self, app: _App, registry: Callable[[], association.Registry] = association.WinRegistry
    ) -> None:
        self._app = app
        self._registry = registry

    def choose(self, kind: str) -> None:
        """Open the dialog of the start screen and the dataset picked (`_App.choose`); its page loads once this call is answered."""
        with self._app.answering():
            self._app.choose(str(kind))

    def open_new(self, kind: str) -> None:
        """Open the dialog of the table's page and the dataset picked in a new process (`_App.open_new`)."""
        self._app.open_new(str(kind))

    def choose_join(self, kind: str) -> str | None:
        """Open the dialog of the joined table and return the path picked, or None (`_App.choose_join`)."""
        return self._app.choose_join(str(kind))

    def choose_save(self, default: str) -> str | None:
        """Open the dialog of the file a save writes and return the path picked, or None (`_App.choose_save`)."""
        return self._app.choose_save(str(default))

    def open_in_ddviz(self) -> None:
        """Open the shown dataset in ddviz (`_App.open_in_ddviz`)."""
        self._app.open_in_ddviz()

    def association_state(self) -> dict[str, object]:
        """Return what the menu's item of the association offers (`ddviewer.desktop.association.AssociationState`); reads only.

        Returns
        -------
        dict
            ``unavailable``, ``associated`` and ``other_choice``.
        """
        state = association.association_state(self._registry(), association.associable_exe())
        return dataclasses.asdict(state)

    def associate(self) -> dict[str, str | None]:
        """Associate ``.parquet`` with this exe; in development write nothing.

        Returns
        -------
        dict
            ``error``: the OS's error, or None; ``other_choice``: the app
            ``UserChoice`` still opens ``.parquet`` with, or None.
        """
        exe = association.associable_exe()
        if exe is None:
            return {"error": association.UNAVAILABLE, "other_choice": None}
        registry = self._registry()
        try:
            association.associate(registry, exe)
        except OSError as error:
            _log.warning("cannot associate .parquet: %s", error)
            return {"error": str(error), "other_choice": None}
        return {"error": None, "other_choice": association.other_choice(registry)}

    def dissociate(self) -> dict[str, str | None]:
        """Remove the Viewer's association of ``.parquet``; in development write nothing.

        Returns
        -------
        dict
            ``error``: the OS's error, or None.
        """
        if association.associable_exe() is None:
            return {"error": association.UNAVAILABLE}
        try:
            association.dissociate(self._registry())
        except OSError as error:
            _log.warning("cannot remove the .parquet association: %s", error)
            return {"error": str(error)}
        return {"error": None}


def run_window(
    path: str | None,
    make_app: MakeApp,
    check: Callable[[str], str | None],
    shutdown_seconds: float,
) -> int:
    """Run the Viewer in its own window until the window closes.

    Parameters
    ----------
    path : str or None
        The dataset to show, which can be opened; None shows the start
        screen.
    make_app : callable
        Builds the UI server's app for a dataset, the token that requests
        must carry and the server's port.
    check : callable
        Why a dataset picked on the start screen cannot be opened, or None.
    shutdown_seconds : float
        How long the server waits for running requests once the window has
        closed, before it cancels them and shuts the app down.

    Returns
    -------
    int
        Exit code: 0 when the run ended normally, 1 when no WebView2
        runtime can be used or the server failed.
    """
    runtime = choose_runtime(APP_NAME, show_warning, webview.settings)
    if runtime is None:
        return 1
    log = RunLog(app_dir(), f"{APP_NAME}-{os.getpid()}.log", keep=KEPT_LOGS, marker=False)
    try:
        log.start()
        logging.getLogger(ACCESS_LOGGER).addFilter(WithoutQuery())
        _log.info("using %s", runtime)
        return 0 if _run(_App(path, make_app, check, shutdown_seconds)) else 1
    finally:
        log.close()


def _run(app: _App) -> bool:
    """Show the window until it closes; return whether everything went well."""
    webview.settings["SHOW_DEFAULT_MENUS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    window = webview.create_window(
        TITLE,
        html=start_page() if app.path is None else loading_page(),
        js_api=_Api(app),
        width=1280,
        height=860,
        min_size=(800, 600),
    )
    app.window = window
    # The window itself now shows that the Viewer is starting.
    window.events.shown += close_splash
    # The OS's app mode is read once: the caption buttons keep its colors.
    TitleBar(theme.caption_colors()).attach(window)
    # Before the window shows: nothing it shows reaches outside the app.
    OfflineGuard(lambda: app.port).attach(window)
    # Not private: private mode deletes the WebView2 user data on every exit.
    webview.start(
        app.start,
        gui="edgechromium",
        private_mode=False,
        storage_path=str(app_dir() / "webview2"),
    )
    app.stop()
    return not app.failed
