"""The app as a window: pywebview shows the UI server running in a thread of the same process.

The server and the window live and die together: closing the window stops the
server, and a server that stops by itself closes the window. The server
listens on a port the OS picks and serves only clients with the token of the
run, which the window hands over in the first URL it opens. The window has no
address bar, so the user sees an app, not a web page.
"""

from __future__ import annotations

import importlib.metadata
import json
import logging
import secrets
import socket
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

import uvicorn
import webview
from webview.dom import DOMEventHandler

from ddviz.desktop.appdir import APP_NAME, app_dir, show_warning
from ddviz.desktop.downloads import Downloads
from ddviz.desktop.drawtab import new_flags, same_data, tab_name
from ddviz.desktop.jsapi import after_this_thread
from ddviz.desktop.memorylevel import MemoryLevel
from ddviz.desktop.offline import OfflineGuard
from ddviz.desktop.ports import browsable_socket
from ddviz.desktop.recent import KINDS, RecentFiles
from ddviz.desktop.runlog import RunLog
from ddviz.desktop.single_instance import Outcome, claim, record_window
from ddviz.desktop.splash import close_splash
from ddviz.desktop.titlebar import (
    CaptionColors,
    TitleBar,
    embedded_script,
    embedded_style,
)
from ddviz.desktop.webview2_access import choose_runtime
from ddviz.desktop.webview2_processes import FrontendProcesses

_log = logging.getLogger(__name__)

#: The window's title before an input is open; with one, ``ddviz - <input>``.
TITLE = "ddviz"

#: The title bar's colors: the row's light gray (``#f3f3f3``, the default of
#: ``static/common/titlebar.css``) and light buttons, whatever the OS's theme.
CAPTION_COLORS = CaptionColors(row=0x00F3F3F3)

# The title bar of the UI server's page, which the window's own pages embed:
# the server does not serve them, and file URLs are not allowed. The row is
# ``static/common``'s, the menu ``static``'s.
_STATIC = Path(__file__).parents[1] / "static"
_TITLEBAR_CSS = embedded_style() + (_STATIC / "titlebar.css").read_text(encoding="utf-8")
_TITLEBAR_JS = embedded_script() + (_STATIC / "js" / "titlebar.js").read_text(encoding="utf-8")
# The Preferences dialog that the title bar's menu opens (`Edit`), as the UI
# server's page has it.
_PREFERENCES_CSS = (_STATIC / "preferences.css").read_text(encoding="utf-8")
_PREFERENCES_JS = (_STATIC / "js" / "preferences.js").read_text(encoding="utf-8")
# The list of what was opened recently, which the chooser shows and the title
# bar's `More…` opens, as the UI server's page has it.
_RECENT_CSS = (_STATIC / "recentlist.css").read_text(encoding="utf-8")
_RECENT_JS = (_STATIC / "js" / "recentlist.js").read_text(encoding="utf-8")


def _page(screen: str, style: str, body: str) -> str:
    """Return one of the window's own pages, with the title bar above `body`.

    Parameters
    ----------
    screen : str
        ``<html data-screen>``: which screen it is, for the title bar's menu
        (`New` is enabled on the UI server's "graph" only).
    style : str
        The page's CSS.
    body : str
        The page's content below the title bar.

    Returns
    -------
    str
        The HTML.
    """
    return (
        f'<!doctype html><html lang="en" class="desktop" data-screen="{screen}">'
        f'<head><meta charset="utf-8"><title>{TITLE}</title>'
        f"<style>{_TITLEBAR_CSS}{_PREFERENCES_CSS}{_RECENT_CSS}{style}</style></head>"
        f"<body><script>{_PREFERENCES_JS}</script><script>{_RECENT_JS}</script>"
        f"<script>{_TITLEBAR_JS}</script>"
        f"{body}</body></html>"
    )


_MESSAGE_STYLE = """html,body{height:100%}body{margin:0;display:flex;
flex-direction:column;font-family:sans-serif;color:#555}
main{flex:1;display:flex;flex-direction:column;gap:12px;align-items:center;
justify-content:center}"""

# The spinner of the window's waits: on the loading pages, and on the
# chooser's cover while an input opens. CSS alone: it turns while Python
# works, without images or timers.
_SPINNER_STYLE = """.spinner{width:28px;height:28px;box-sizing:border-box;
border:3px solid #ddd;border-top-color:#1a73e8;border-radius:50%;
animation:ddviz-spin .8s linear infinite}
@keyframes ddviz-spin{to{transform:rotate(360deg)}}"""

_SPINNER = '<div class="spinner" aria-hidden="true"></div>'


def _waiting(text: str) -> str:
    """Return a loading page: the spinner above `text`."""
    return _page(
        "loading", _MESSAGE_STYLE + _SPINNER_STYLE, f"<main>{_SPINNER}<span>{text}</span></main>"
    )


_LOADING = _waiting("Starting…")

# Shown while `New` stops the open input's server, before the chooser.
_CLOSING = _waiting("Closing the previous data…")

# Shown when no input was given, and after `New`: the OS has no dialog that
# picks a file or a folder, so the user first picks which (several files may
# be picked); a folder's subfolders are read only when ticked. The buttons
# call `_Api` through pywebview's JS API. Parquet files dropped from Explorer
# anywhere below the title bar (`#drop`) open too: the page only highlights
# while files are dragged there and keeps WebView2 from navigating to what is
# dropped anywhere; `_App.drop` receives the drop on `#drop` through
# pywebview's DOM events, which alone carry the files' full paths. A file of
# the drawing settings (`ddviz.shared.drawfile`), picked or dropped alone,
# opens its data with them; when the data is not found, `#pending` tells it
# until other data is picked for the settings or they are dropped ("Don't use
# the drawing settings"). When the table joined to it is not found, it tells
# that too, with "Open without the join" to open the data without the join.
# Below the notes, the recently opened list (`static/js/recentlist.js`), read
# from the window when the page loads and after an item is pressed, opens an
# item as the buttons open what they pick (`_App.open_recent`); without items,
# it is not shown. The title bar's `File` opens through the same calls
# (`window.ddvizChooserChoose`, `window.ddvizChooserOpenRecent`) and reads
# the list again after `Clear Recent` (`window.ddvizRecentChanged`).
# Once an input is to open, `_App._open_chosen` calls `window.ddvizOpening`,
# which covers `#drop` with the spinner and stops the page; nothing removes
# the cover, since the window never comes back to the page: `_App._open`
# loads the input's page, or closes the window when it fails.
_CHOOSER = _page(
    "chooser",
    """html,body{height:100%}body{margin:0;display:flex;flex-direction:column;
font-family:sans-serif;color:#333}
#drop{position:relative;flex:1;min-height:0;display:flex;align-items:center;
justify-content:center;background:#f6f6f6;box-sizing:border-box;
border:3px solid transparent}
#drop.dragging{background:#e8f0fe;border:3px dashed #1a73e8}
main{display:flex;flex-direction:column;gap:14px;padding:28px 36px;
background:#fff;border:1px solid #ddd;border-radius:6px;min-width:320px}
h1{font-size:16px;margin:0 0 4px}.row button{font-size:14px;padding:8px 14px}
main{max-width:640px;max-height:calc(100% - 40px);box-sizing:border-box;overflow:auto}
#recent{display:flex;flex-direction:column;gap:6px}#recent[hidden]{display:none}
#recent h2{font-size:14px;margin:4px 0 0}
.row{display:flex;gap:10px}label,p{font-size:13px}p{margin:0;color:#666}
#error{color:#c5221f}#error:empty{display:none}
#pending{color:#333;max-width:520px;overflow-wrap:anywhere}
#opening{position:absolute;inset:0;display:flex;flex-direction:column;gap:12px;
align-items:center;justify-content:center;background:rgba(246,246,246,0.8);
font-size:14px;color:#555}#opening[hidden]{display:none}"""
    + _SPINNER_STYLE,
    """<div id="drop"><main><h1>Open Parquet data</h1>
<div class="row"><button type="button" id="file">Open files…</button>
<button type="button" id="folder">Open folder…</button></div>
<label><input type="checkbox" id="recursive"> Include subfolders when opening a folder</label>
<p>You can select several files; they are stacked into one table.</p>
<p>Opening drawing settings (.json) opens their data with the same settings.</p>
<p id="error" role="alert"></p>
<p id="pending" role="status" hidden><span id="pending-text"></span>
<a href="#" id="forget-join" hidden>Open without the join</a>
<a href="#" id="forget">Don't use the drawing settings</a></p>
<section id="recent" hidden><h2>Recently opened</h2><div id="recent-list"></div></section></main>
<div id="opening" hidden>"""
    + _SPINNER
    + """<span role="status">Opening…</span></div></div>
<script>
const drop = document.getElementById("drop");
const recursive = document.getElementById("recursive");
const error = document.getElementById("error");
const buttons = drop.querySelectorAll("button");
async function call(name, ...args) {
  error.textContent = "";
  for (const b of buttons) b.disabled = true;
  try { await window.pywebview.api[name](...args); }
  finally { for (const b of buttons) b.disabled = false; }
}
window.ddvizChooserChoose = (kind) => call("choose", kind, kind === "folder" && recursive.checked);
document.getElementById("file").onclick = () => window.ddvizChooserChoose("file");
document.getElementById("folder").onclick = () => window.ddvizChooserChoose("folder");
const recent = document.getElementById("recent");
async function readRecent() {
  const entries = await window.pywebview.api.recent();
  recent.hidden = entries.length === 0;
  const list = window.ddvizRecentList.build(entries, (entry) => window.ddvizChooserOpenRecent(entry));
  document.getElementById("recent-list").replaceChildren(list);
}
window.ddvizRecentChanged = readRecent;
window.ddvizChooserOpenRecent = async (entry) => {
  await call("open_recent", entry);
  await readRecent();
};
if (window.pywebview?.api?.recent) readRecent();
else window.addEventListener("pywebviewready", readRecent, { once: true });
window.ddvizDropError = (text) => { error.textContent = text; };
const pending = document.getElementById("pending");
const forgetJoin = document.getElementById("forget-join");
window.ddvizPendingDraw = (text, join = false) => {
  pending.hidden = text === null;
  forgetJoin.hidden = !join;
  document.getElementById("pending-text").textContent = text ?? "";
};
document.getElementById("forget").onclick = (e) => {
  e.preventDefault();
  window.ddvizPendingDraw(null);
  call("forget_draw");
};
forgetJoin.onclick = (e) => {
  e.preventDefault();
  window.ddvizPendingDraw(null);
  call("forget_join");
};
// An input is opening: `inert` keeps the buttons, the checkbox and the links
// from working whatever `call` gives back, and dragged files are not
// highlighted any more.
let opening = false;
window.ddvizOpening = () => {
  opening = true;
  idle();
  document.querySelector("main").inert = true;
  document.getElementById("opening").hidden = false;
};
// Entering a child fires dragenter before the parent's dragleave, so a
// count of the elements entered stays above 0 until the drag leaves the
// area, is cancelled, or drops: the highlight does not flicker.
let entered = 0;
const files = (e) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
function idle() { entered = 0; drop.classList.remove("dragging"); }
drop.addEventListener("dragenter", (e) => {
  if (opening || !files(e)) return;
  if (entered++ === 0) { error.textContent = ""; drop.classList.add("dragging"); }
});
drop.addEventListener("dragleave", (e) => {
  if (files(e) && entered > 0 && --entered === 0) idle();
});
document.addEventListener("dragenter", (e) => e.preventDefault());
document.addEventListener("dragover", (e) => {
  e.preventDefault();
  e.dataTransfer.dropEffect = !opening && files(e) && drop.contains(e.target) ? "copy" : "none";
});
document.addEventListener("drop", (e) => { e.preventDefault(); idle(); });
window.addEventListener("blur", idle);
</script>""",
)

#: Shown on the chooser when a drop has a folder or another kind of file.
DROP_NOT_PARQUET = "Drop only .parquet files."
#: Shown on the chooser when a dropped file's path is unknown or the file is gone.
DROP_UNREADABLE = "Could not check the dropped files. Check the files and try again."
#: Shown on the chooser when a drop has a file of the drawing settings and anything else.
DROP_ONE_DRAW_FILE = "Drop only one drawing settings file."
#: Shown on the chooser when the dialog's files have one of the drawing settings and anything else.
CHOOSE_ONE_DRAW_FILE = "Select only one drawing settings file."


def tabs_full_message(name: str) -> str:
    """Return the graph's error for a file of its data (`same_data`) that cannot open in a new tab: the tabs are at their limit."""
    return f'Close a tab first to open "{name}".'


def no_parquet_message(path: str, recursive: bool) -> str:
    """Return the chooser's error for a folder without a Parquet file to read.

    Parameters
    ----------
    path : str
        The folder's absolute path, as it was picked.
    recursive : bool
        Whether its subfolders were looked in too.

    Returns
    -------
    str
        The message, which names the subfolders when they were looked in.
    """
    where = f'"{path}" or its subfolders' if recursive else f'"{path}"'
    return f"No .parquet files in {where}."


def _folder_name(path: str) -> str:
    """Return a folder's name; a drive's root, which has none, is named by its path."""
    return Path(path).name or path


def recent_name(kind: str, paths: list[str], recursive: bool, label: Callable[[list[str]], str]) -> str:
    """Return the name of an item of the recently opened list, as the menu and the lists show it.

    Parameters
    ----------
    kind : str
        ``"files"``, ``"folder"`` or ``"draw"`` (`ddviz.desktop.recent.KINDS`).
    paths : list of str
        The item's paths.
    recursive : bool
        For a folder, whether its subfolders are read.
    label : callable
        Names Parquet files as the window's title does (`input_label`).

    Returns
    -------
    str
        Parquet files as the title names them; a folder's name, followed by
        `` (with subfolders)`` when they are read; a file of the drawing
        settings' name.
    """
    if kind == "folder":
        return _folder_name(paths[0]) + (" (with subfolders)" if recursive else "")
    if kind == "draw":
        return Path(paths[0]).name
    return label(paths)


def open_name(paths: list[str], recursive: bool, label: Callable[[list[str]], str]) -> str:
    """Return the name of data the graph's page is to open, for `open_confirm`: a folder's says whether its subfolders are read."""
    if len(paths) == 1 and Path(paths[0]).is_dir():
        return _folder_name(paths[0]) + (" (with subfolders)" if recursive else " (without subfolders)")
    return label(paths)


def open_confirm(name: str) -> str:
    """Return the question asked before the graph's page leaves the graph to open `name`."""
    return f"This discards all tabs and opens {name}."


def missing_paths(kind: str, paths: list[str]) -> list[str]:
    """Return the paths of an item of the recently opened list that are not there: neither a file nor a folder, or for a file of the drawing settings, no file."""
    if kind == "draw":
        return [] if Path(paths[0]).is_file() else [paths[0]]
    return [p for p in paths if not Path(p).exists()]


def _recent_item(entry: dict) -> tuple[str, list[str], bool]:
    """Return the kind, paths and subfolders of an item of the recently opened list sent by a page.

    Raises
    ------
    ValueError
        When it is not an item's shape.
    """
    kind, paths = entry.get("kind"), entry.get("paths")
    if kind not in KINDS or not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        raise ValueError(f"not an item of the recently opened list: {entry!r}")
    return kind, list(paths), bool(entry.get("recursive"))


#: The kinds of files of the chooser's dialog.
OPEN_FILE_TYPES = ("Parquet (*.parquet)", "Drawing settings (*.json)", "All files (*.*)")
#: Covers the chooser with the spinner once an input is to open (`_App._open_chosen`).
OPENING_SCRIPT = "window.ddvizOpening()"
#: The kinds of files of the join dialog's OS dialog: Parquet only.
JOIN_FILE_TYPES = ("Parquet (*.parquet)",)


def is_draw_file(name: str) -> bool:
    """Return whether a file named `name` is taken as a file of the drawing settings (``.json`` in any case)."""
    return name.lower().endswith(".json")


def dropped_paths(event: dict) -> tuple[list[str], str | None]:
    """Check the files of a drop on the chooser: existing Parquet files, or one file of the drawing settings alone.

    Parameters
    ----------
    event : dict
        The ``drop`` event as pywebview's DOM events hand it over: each item
        of ``dataTransfer.files`` has its ``name`` and, on WebView2, the full
        path as ``pywebviewFullPath``.

    Returns
    -------
    paths : list of str
        The files' paths in the order dropped (a file of the drawing settings
        alone), or empty when the drop is to be refused or carried no files
        (a link or text, which is ignored).
    error : str or None
        Why the whole drop is refused: `DROP_NOT_PARQUET` when any item is a
        folder (even one named ``*.parquet`` or ``*.json``) or ends in
        neither ``.parquet`` nor ``.json`` (in any case), else
        `DROP_ONE_DRAW_FILE` when a ``.json`` comes with any other item, else
        `DROP_UNREADABLE` when any item's absolute path is unknown or no file
        is there any more; None otherwise.
    """
    items = (event.get("dataTransfer") or {}).get("files") or []
    paths: list[str] = []
    wrong = unknown = drawn = False
    for item in items:
        full = item.get("pywebviewFullPath") or ""
        path = Path(full) if full else None
        name = path.name if path is not None else str(item.get("name") or "")
        if is_draw_file(name):
            drawn = True
        elif not name.lower().endswith(".parquet"):
            wrong = True
            continue
        if path is None or not path.is_absolute():
            unknown = True
        elif path.is_dir():
            wrong = True
        elif not path.is_file():
            unknown = True
        else:
            paths.append(full)
    if wrong:
        return [], DROP_NOT_PARQUET
    if drawn and len(items) > 1:
        return [], DROP_ONE_DRAW_FILE
    if unknown:
        return [], DROP_UNREADABLE
    return paths, None


def _with_join(content: dict, paths: list[str], recursive: bool) -> dict:
    """Return the content of a file of the drawing settings with the table joined at `paths`.

    The page joins the table it is handed (``source.join``), found or
    picked on the chooser, in place of the one the file names.
    """
    source = content["source"]
    join = {**source["join"], "paths": list(paths), "recursive": recursive}
    return {**content, "source": {**source, "join": join}}


class OpenedDrawFile(Protocol):
    """A file of the drawing settings opened (`ddviz.shared.drawfile.Opened`)."""

    content: dict
    recursive: bool
    found: list[str]
    missing: list[str]
    join_found: list[str]
    join_missing: list[str]


class DrawFiles(Protocol):
    """What the window does with files of the drawing settings (`ddviz.shared.drawfile.DrawFileIO`; the window does not import it)."""

    def read(self, json_path: Path) -> OpenedDrawFile:
        """Read a file and find its data; raise `ValueError` with the message the chooser shows."""

    def default_name(self, first: Path) -> str:
        """Return the default name of the file for an input whose first item is `first`."""

    def write(self, content: dict, target: Path) -> None:
        """Write the file's content at `target` with the input's paths from there; raise `OSError`."""


class _App:
    """Runs the UI server in a thread and points the window at it.

    `New` (`new`) stops the server of the open input and shows the chooser
    again in the same window, for another input. A file of the drawing
    settings picked on the chooser opens its data with them
    (`_read_draw_file`). The graph's `Open files…`, `Open folder…` and
    `Open Recent` pick what to open first (`pick_open`, `pick_recent`),
    then, once confirmed, go back to the chooser and open it there
    (`open_picked`). Each input opened, and each file of the drawing settings
    opened or saved, goes first in the recently opened list (`RecentFiles`).
    """

    def __init__(
        self,
        window: webview.Window,
        paths: list[str] | None,
        recursive: bool,
        make_app: Callable[[list[str], bool, str, dict | None], object],
        label: Callable[[list[str]], str],
        has_parquet: Callable[[list[str], bool], bool],
        draw_files: DrawFiles,
        recent: RecentFiles,
    ) -> None:
        self._window = window
        self._paths = paths
        self._recursive = recursive
        self._make_app = make_app
        self._label = label
        self._has_parquet = has_parquet
        self._draw_files = draw_files
        self._recent = recent
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._closing = False
        # Held from opening an input until `New` lets the chooser open another.
        self._opened = threading.Lock()
        # One input at a time from the chooser: a dialog, a drop.
        self._choosing = threading.Lock()
        # One `New` at a time.
        self._renewing = threading.Lock()
        # Set in the thread of a call from the chooser's JS API (`answering`):
        # the input's page loads once that thread has ended.
        self._answering = threading.local()
        # Whether the window shows the open input's page, which `New` leaves.
        self._serving = False
        # How many times the chooser was loaded, and the load whose drops are
        # received: each load subscribes once.
        self._chooser_loads = 0 if paths else 1
        self._watched = 0
        # The drawing settings of a file opened on the chooser, until the
        # input opened next takes them: kept while its data is not found.
        # Their `source.join` holds the paths of the table joined as found
        # or picked (`_with_join`).
        self._pending: dict | None = None
        # The file, whose name the chooser's messages name, and the paths of
        # its table joined found at none of their paths.
        self._pending_path: Path | None = None
        self._join_missing: list[str] = []
        # The input of the settings, picked or found, while the table joined
        # to it is not found: the data picked next is that table.
        self._waiting: tuple[list[str], bool] | None = None
        # The file of the drawing settings the open input opened with, which
        # is its first graph tab's file (`opened_draw_file`); None when it
        # opened without one. Each tab's file is the page's, given to
        # `save_draw_file`.
        self._draw_path: Path | None = None
        # What the graph's page picked to open, until it is confirmed
        # (`open_picked`) or not (`forget_picked`): opens it on the chooser.
        self._picked_open: Callable[[], None] | None = None
        # The port of the input's server while the window shows its page or
        # opens it; the only one the window may navigate to (`OfflineGuard`).
        self.port: int | None = None
        self.failed = False

    def start(self) -> None:
        """Start the server for the input given, if any; otherwise the chooser page waits for one.

        Runs in pywebview's thread once the window is shown.
        """
        if self._paths:
            self._open(self._paths, self._recursive)

    @contextmanager
    def answering(self) -> Generator[None]:
        """Run a call from the chooser's JS API: an input it opens loads its page once this thread has ended.

        pywebview hands the call's result to the chooser in this thread
        after the call returns (`after_this_thread`); the input's page
        loaded before that would get the result in place of the chooser,
        which logs a `JavascriptException` (Issue #589).
        """
        self._answering.active = True
        try:
            yield
        finally:
            self._answering.active = False

    def choose(self, kind: str, recursive: bool) -> None:
        """Ask for Parquet files or a folder with the OS dialog, then start the server for them.

        Parameters
        ----------
        kind : str
            ``"file"`` (one or several files, read one after another as one
            table) or ``"folder"``.
        recursive : bool
            For a folder, also read the files in its subfolders.
        """
        if not self._choosing.acquire(blocking=False):
            return
        try:
            if kind == "folder":
                chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            else:
                chosen = self._window.create_file_dialog(
                    webview.FileDialog.OPEN,
                    allow_multiple=True,
                    file_types=OPEN_FILE_TYPES,
                )
            if not chosen:
                return
            if kind == "folder":
                self._picked([chosen[0]], recursive)
                if self._serving:
                    self._recent.set_last_recursive(recursive)
            elif any(is_draw_file(p) for p in chosen):
                if len(chosen) > 1:
                    self._show_error(CHOOSE_ONE_DRAW_FILE)
                else:
                    self._read_draw_file(Path(chosen[0]))
            else:
                self._picked(list(chosen), False)
        finally:
            self._choosing.release()

    def drop(self, event: dict) -> None:
        """Open the Parquet files dropped on the chooser, as files picked in the dialog are.

        A drop with anything else opens nothing and tells why on the page; a
        drop without files (a link or text) is ignored, and so is one made
        while a dialog is open or an input is being opened.

        Parameters
        ----------
        event : dict
            The ``drop`` event from pywebview's DOM events (`dropped_paths`).
        """
        if not self._choosing.acquire(blocking=False):
            return
        try:
            paths, error = dropped_paths(event)
            if error is not None:
                self._show_error(error)
            elif len(paths) == 1 and is_draw_file(paths[0]):
                self._read_draw_file(Path(paths[0]))
            elif paths:
                self._picked(paths, False)
        finally:
            self._choosing.release()

    def _show_error(self, text: str) -> None:
        """Show `text` as the chooser's error."""
        self._window.run_js(f"window.ddvizDropError({json.dumps(text)})")

    def _read_draw_file(self, json_path: Path) -> None:
        """Open the data of the file of the drawing settings `json_path` with them.

        Each input, and each of the table joined to it, is looked for at its
        absolute path, then at its path from the file (`DrawFiles.read`).
        When an input is found at neither, the chooser says so and keeps the
        settings for the data picked next, until another file of them
        replaces them or `forget_draw` drops them. When the input is known
        but the table joined is not found, the chooser asks for that table
        (`_picked`). A file that cannot be read, or whose data found is a
        folder without a Parquet file to read, tells why and leaves the
        chooser as it was.

        Parameters
        ----------
        json_path : pathlib.Path
            The file picked or dropped.
        """
        try:
            draw = self._checked_draw_file(json_path)
        except ValueError as error:
            self._show_error(str(error))
            return
        self._use_draw_file(json_path, draw)

    def _checked_draw_file(self, json_path: Path) -> OpenedDrawFile:
        """Read the file of the drawing settings `json_path` and find its data (`DrawFiles.read`).

        Raises
        ------
        ValueError
            With the message to show: the file cannot be read, or its data
            found is a folder without a Parquet file to read.
        """
        draw = self._draw_files.read(json_path)
        if not draw.missing and not self._has_parquet(draw.found, draw.recursive):
            raise ValueError(no_parquet_message(draw.found[0], draw.recursive))
        return draw

    def _use_draw_file(self, json_path: Path, draw: OpenedDrawFile) -> None:
        """Keep the drawing settings of the file `json_path` read (`_checked_draw_file`) for the next input, and open their data when it is found."""
        content = draw.content
        if draw.join_found:
            join = content["source"]["join"]
            content = _with_join(content, draw.join_found, join["recursive"])
        self._pending = content
        self._pending_path = json_path
        self._join_missing = list(draw.join_missing)
        self._waiting = None
        if draw.missing:
            text = (
                f'Data for the drawing settings "{json_path.name}" was not found: '
                f"{', '.join(draw.missing)}. Choose the data."
            )
            self._window.run_js(f"window.ddvizPendingDraw({json.dumps(text)})")
            return
        self._picked(draw.found, draw.recursive)

    def _picked(self, paths: list[str], recursive: bool) -> None:
        """Open the data picked or dropped on the chooser, or found for a file of the drawing settings.

        While the table joined to the settings' input is not found, the
        input waits: the chooser asks for that table, and the data picked
        next is that table, which the input then opens with.

        A folder without a Parquet file to read (`has_parquet`) opens
        nothing and tells so; the settings and the input waiting stay.

        Parameters
        ----------
        paths : list of str
            The data's paths.
        recursive : bool
            For a folder, also read the files in its subfolders.
        """
        if not self._has_parquet(paths, recursive):
            self._show_error(no_parquet_message(paths[0], recursive))
            return
        if self._waiting is not None:
            (opened, opened_recursive), self._waiting = self._waiting, None
            self._pending = _with_join(self._pending, paths, recursive)
            self._join_missing = []
            self._open_chosen(opened, opened_recursive)
            return
        if self._pending_path is not None and self._join_missing:
            self._waiting = (paths, recursive)
            text = (
                f'Data to join for the drawing settings "{self._pending_path.name}" was not found: '
                f"{', '.join(self._join_missing)}. Choose the data to join."
            )
            self._window.run_js(f"window.ddvizPendingDraw({json.dumps(text)}, true)")
            return
        self._open_chosen(paths, recursive)

    def _open_chosen(self, paths: list[str], recursive: bool) -> None:
        """Cover the chooser with the spinner, then open the input it chose (`_open`).

        Every way the chooser opens an input comes here, and only those: a
        dialog closed, an error, a message that asks for data, or
        `forget_draw` leaves the chooser as it is. `start` opens the input
        given directly, on the loading page with its own spinner. Once an
        input is open, nothing more opens (`_open`), and the cover is not
        asked for again.
        """
        if self._opened.locked():
            return
        self._window.run_js(OPENING_SCRIPT)
        self._open(paths, recursive)

    def choose_join(self, kind: str) -> list[str] | None:
        """Ask for the table to join with the OS dialog: Parquet files or a folder.

        Parameters
        ----------
        kind : str
            ``"files"`` (one or several Parquet files) or ``"folder"``.

        Returns
        -------
        list of str or None
            The paths chosen, or None when the dialog was closed.

        Raises
        ------
        ValueError
            For another `kind`.
        """
        if kind == "folder":
            chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        elif kind == "files":
            chosen = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=True,
                file_types=JOIN_FILE_TYPES,
            )
        else:
            raise ValueError(f"unknown kind: {kind}")
        if not chosen:
            return None
        return [chosen[0]] if kind == "folder" else list(chosen)

    def forget_draw(self) -> None:
        """Drop the drawing settings kept for the next input (the chooser's "Don't use the drawing settings"), and the input waiting for its table joined."""
        self._pending = None
        self._pending_path = None
        self._join_missing = []
        self._waiting = None

    def forget_join(self) -> None:
        """Open the input waiting for its table joined without the join (the chooser's "Open without the join").

        The settings' ``source.join`` becomes null: the page applies them to
        the input alone, leaving out the joined columns.
        """
        if not self._choosing.acquire(blocking=False):
            return
        try:
            if self._waiting is None:
                return
            (paths, recursive), self._waiting = self._waiting, None
            self._pending = {**self._pending, "source": {**self._pending["source"], "join": None}}
            self._join_missing = []
            self._open_chosen(paths, recursive)
        finally:
            self._choosing.release()

    def opened_draw_file(self) -> str | None:
        """Return the file of the drawing settings the open input opened with, its first graph tab's file; None without one."""
        return None if self._draw_path is None else str(self._draw_path)

    def save_draw_file(self, text: str, path: str | None) -> dict | None:
        """Save the drawing settings to the graph tab's file of them without asking; without one, as `save_draw_file_as`.

        Parameters
        ----------
        text : str
            The file's content from the page (``POST /api/draw-file``); its
            ``source.relative`` is set from where it is saved
            (`DrawFiles.write`).
        path : str or None
            The file of the drawing settings of the graph tab saved: the one
            it opened with or last saved to (`opened_draw_file`, the
            ``path`` of a save's answer, `pick_open`'s ``tab``), or None.

        Returns
        -------
        dict or None
            ``{"saved": <file name>, "path": <file>}``, ``{"error": <reason>}``
            when it could not be written, or None when the dialog was closed.
        """
        if path is None:
            return self.save_draw_file_as(text, None)
        return self._write_draw_file(json.loads(text), Path(path))

    def save_draw_file_as(self, text: str, path: str | None) -> dict | None:
        """Save a file of the drawing settings where the user picks with the OS dialog.

        The dialog starts at the graph tab's file of them, if any; else in
        the folder of the input's first path, with its default name.

        Parameters
        ----------
        text : str
            The file's content, as `save_draw_file` takes it.
        path : str or None
            The graph tab's file of the drawing settings, as `save_draw_file`
            takes it.

        Returns
        -------
        dict or None
            As `save_draw_file`.
        """
        content = json.loads(text)
        if path is not None:
            folder, name = Path(path).parent, Path(path).name
        else:
            first = Path(content["source"]["paths"][0])
            folder, name = first.parent, self._draw_files.default_name(first)
        chosen = self._window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=str(folder),
            save_filename=name,
            file_types=("Drawing settings (*.json)",),
        )
        if not chosen:
            return None
        return self._write_draw_file(content, Path(chosen if isinstance(chosen, str) else chosen[0]))

    def _write_draw_file(self, content: dict, target: Path) -> dict:
        """Write the file of the drawing settings at `target`; once written, it is the graph tab's file of them (the answer's ``path``) and goes first in the recently opened list."""
        try:
            self._draw_files.write(content, target)
        except OSError as error:
            return {"error": error.strerror or str(error)}
        self._recent.add("draw", [str(target.resolve())], False)
        return {"saved": target.name, "path": str(target)}

    def recent(self) -> list[dict]:
        """Return the recently opened list, newest first, each item with its ``name`` (`recent_name`)."""
        return [
            {**e, "name": recent_name(e["kind"], e["paths"], e["recursive"], self._label)}
            for e in self._recent.entries()
        ]

    def clear_recent(self) -> None:
        """Empty the recently opened list (`File → Open Recent → Clear Recent`)."""
        self._recent.clear()

    def open_recent(self, entry: dict) -> None:
        """Open an item of the recently opened list on the chooser, as the chooser opens what it picks.

        An item not found opens nothing: it is marked in the list, and the
        chooser tells which paths were not found.

        Parameters
        ----------
        entry : dict
            The item's ``kind``, ``paths`` and ``recursive`` (`recent`).
        """
        if not self._choosing.acquire(blocking=False):
            return
        try:
            kind, paths, recursive = _recent_item(entry)
            gone = self._gone(kind, paths, recursive)
            if gone is not None:
                self._show_error(gone)
            elif kind == "draw":
                self._read_draw_file(Path(paths[0]))
            else:
                self._picked(paths, recursive)
        finally:
            self._choosing.release()

    def _gone(self, kind: str, paths: list[str], recursive: bool) -> str | None:
        """Return why an item of the recently opened list cannot open, marking it in the list; None when all its paths are there."""
        gone = missing_paths(kind, paths)
        if not gone:
            return None
        self._recent.mark_missing(kind, paths, recursive)
        name = recent_name(kind, paths, recursive, self._label)
        return f'"{name}" was not found: {", ".join(gone)}.'

    def pick_open(self, kind: str, here: dict | None) -> dict | None:
        """Ask for what the graph's `Open files…` or `Open folder…` opens with the OS dialog, and check it before the graph is left.

        A folder's subfolders are read as the last folder opened with
        `Open folder…` (`RecentFiles.last_recursive`). A file of the drawing
        settings of the graph's data opens in a new graph tab instead
        (`_pick_draw`).

        Parameters
        ----------
        kind : str
            ``"file"`` (Parquet files, or one file of the drawing settings)
            or ``"folder"``.
        here : dict or None
            The graph's data and tabs: ``{"source": {paths, recursive, join,
            flags}, "full": <the tabs are at their limit>}``; None when the
            page could not tell, which opens every file from the chooser.

        Returns
        -------
        dict or None
            ``{"confirm": <text>}`` to ask before `open_picked`,
            ``{"tab": {...}}`` for the page to open in a new tab
            (`_pick_draw`), ``{"error": <text>}`` when it cannot open, or None
            when the dialog was closed.
        """
        if kind == "folder":
            chosen = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            if not chosen:
                return None
            return self._pick_data([chosen[0]], self._recent.last_recursive())
        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True, file_types=OPEN_FILE_TYPES
        )
        if not chosen:
            return None
        if any(is_draw_file(p) for p in chosen):
            if len(chosen) > 1:
                return {"error": CHOOSE_ONE_DRAW_FILE}
            return self._pick_draw(Path(chosen[0]), here)
        return self._pick_data(list(chosen), False)

    def pick_recent(self, entry: dict, here: dict | None) -> dict:
        """Check an item of the recently opened list that the graph's page opens, before the graph is left (`pick_open`).

        An item not found is marked in the list.

        Parameters
        ----------
        entry : dict
            The item's ``kind``, ``paths`` and ``recursive`` (`recent`).
        here : dict or None
            The graph's data and tabs, as `pick_open` takes them.

        Returns
        -------
        dict
            ``{"confirm": <text>}``, ``{"tab": {...}}`` or ``{"error": <text>}``.
        """
        kind, paths, recursive = _recent_item(entry)
        gone = self._gone(kind, paths, recursive)
        if gone is not None:
            return {"error": gone}
        if kind == "draw":
            return self._pick_draw(Path(paths[0]), here)
        return self._pick_data(paths, recursive)

    def _pick_data(self, paths: list[str], recursive: bool) -> dict:
        """Keep data for `open_picked`; a folder without a Parquet file to read is refused."""
        if not self._has_parquet(paths, recursive):
            return {"error": no_parquet_message(paths[0], recursive)}
        self._picked_open = lambda: self._picked(paths, recursive)
        return {"confirm": open_confirm(open_name(paths, recursive, self._label))}

    def _pick_draw(self, json_path: Path, here: dict | None) -> dict:
        """Check a file of the drawing settings the graph's page opens; one that cannot be read is refused.

        A file of the graph's data (`same_data`) opens in a new graph tab
        without asking: the answer's ``tab`` holds its ``settings`` and
        ``columns``, the flag columns the graph lacks (``flags``,
        `new_flags`), the tab's ``name`` (`tab_name`), its file (``path``)
        and the file's name (``file``); it goes first in the recently opened
        list. At the limit of the tabs it is refused (`tabs_full_message`).
        A file of other data is kept for `open_picked`, which leaves every
        tab.
        """
        try:
            draw = self._checked_draw_file(json_path)
        except ValueError as error:
            return {"error": str(error)}
        content = draw.content
        if here is not None and same_data(content, draw.found, draw.join_found, here["source"]):
            if here["full"]:
                return {"error": tabs_full_message(json_path.name)}
            self._recent.add("draw", [str(json_path.resolve())], False)
            tab = {
                "settings": content["settings"],
                "columns": content["columns"],
                "flags": new_flags(content, here["source"]),
                "name": tab_name(json_path),
                "path": str(json_path),
                "file": json_path.name,
            }
            return {"tab": tab}
        self._picked_open = lambda: self._use_draw_file(json_path, draw)
        return {"confirm": open_confirm(json_path.name)}

    def forget_picked(self) -> None:
        """Drop what the graph's page picked to open: the user did not confirm it."""
        self._picked_open = None

    def open_picked(self) -> None:
        """Open what the graph's page picked (`pick_open`, `pick_recent`) once confirmed.

        As `New`, stops the open input's server and shows the chooser; then
        opens it there as the chooser opens what it picks: the chooser's
        cover, then the input's page, or the chooser's message that asks for
        the data of the drawing settings or the table to join.
        """
        if not self._renewing.acquire(blocking=False):
            return
        try:
            opening, self._picked_open = self._picked_open, None
            if opening is None or not self._close_input():
                return
            with self._choosing:
                opening()
        finally:
            self._renewing.release()

    def watch_drops(self) -> None:
        """Receive drops on the chooser; pywebview calls this when a page has loaded.

        Each load of the chooser subscribes once, to the area below the title
        bar (``#drop``): at the start without an input, and after `New`. The
        other pages (loading, the UI server's) subscribe to nothing.
        """
        load = self._chooser_loads
        if load == self._watched or self._opened.locked():
            return
        area = self._window.dom.get_element("#drop")
        if area is None:  # another page is still loaded
            return
        self._watched = load
        # pywebview types `Event.__iadd__` as taking a callable, yet its DOM events take a DOMEventHandler.
        area.events.drop += DOMEventHandler(self.drop, prevent_default=True)  # ty: ignore[unsupported-operator]

    def cancel(self) -> None:
        """Close the window; the run ends normally, as with the close button."""
        self._closing = True
        self._window.destroy()

    def quit(self) -> None:
        """Close the window from the app menu's `Quit` (`cancel`)."""
        self.cancel()

    def version(self) -> str:
        """Return ddviz's version for the app menu's `Version`.

        Returns
        -------
        str
            The installed package's version, which is the ``VERSION`` of the
            source it was built from (the exe carries the package's metadata).
        """
        return importlib.metadata.version("ddviz")

    def new(self) -> None:
        """Stop the open input's server and show the chooser again, in the same window.

        The app menu's `New`, after the user confirmed it. Does nothing while
        no input's page is shown (the chooser, starting) or another `New` is
        under way. The server's shutdown stops its workers and removes its
        task outputs; the window keeps its place, size and maximized state.
        """
        if not self._renewing.acquire(blocking=False):
            return
        try:
            self._close_input()
        finally:
            self._renewing.release()

    def _close_input(self) -> bool:
        """Stop the open input's server and show the chooser again; return whether the chooser is shown.

        Shows nothing while no input's page is shown, or once the window is
        closing.
        """
        if not self._serving:
            return False
        self._serving = False
        self.port = None
        self._window.load_html(_CLOSING)
        server, thread = self._server, self._thread
        self._server = None
        server.should_exit = True
        thread.join()
        if self._closing:
            return False
        self._thread = None
        self._paths = None
        self._draw_path = None
        self._window.title = TITLE
        self._chooser_loads += 1
        self._opened.release()
        self._window.load_html(_CHOOSER)
        return True

    def _open(self, paths: list[str], recursive: bool) -> None:
        """Start the server for an input and show it in the window; only the first call does."""
        if not self._opened.acquire(blocking=False):
            return
        initial_draw, self._pending = self._pending, None
        draw_path, self._pending_path = self._pending_path, None
        self._join_missing, self._waiting = [], None
        try:
            paths = list(dict.fromkeys(str(Path(p).resolve()) for p in paths))
            self._window.title = f"ddviz - {self._label(paths)}"
            sock = browsable_socket()
            port = sock.getsockname()[1]
            token = secrets.token_urlsafe(32)
            config = uvicorn.Config(
                self._make_app(paths, recursive, token, initial_draw),
                log_config=None,
                access_log=False,
            )
            server = uvicorn.Server(config)
            thread = threading.Thread(
                target=self._serve, args=(server, sock), name="server", daemon=True
            )
            self._server, self._thread = server, thread
            thread.start()
            while not server.started and thread.is_alive():
                thread.join(0.02)
            if server.started:
                _log.info("serving on port %d", port)
                self._serving = True
                self.port = port
                self._remember(paths, recursive, draw_path)
                self._show(f"http://127.0.0.1:{port}/?token={token}")
        except Exception:  # noqa: BLE001 - logged; the run fails and the window closes
            _log.exception("failed to start")
            self.failed = True
            self._window.destroy()

    def _remember(self, paths: list[str], recursive: bool, draw_path: Path | None) -> None:
        """Put the input opened first in the recently opened list, or the file of the drawing settings it opened with, its first graph tab's file (`opened_draw_file`)."""
        self._draw_path = draw_path
        if draw_path is not None:
            self._recent.add("draw", [str(draw_path.resolve())], False)
        elif len(paths) == 1 and Path(paths[0]).is_dir():
            self._recent.add("folder", paths, recursive)
        else:
            self._recent.add("files", paths, False)

    def _show(self, url: str) -> None:
        """Load the input's page at `url`; in a call from the chooser's JS API, once its thread has ended (`answering`)."""
        if getattr(self._answering, "active", False):
            after_this_thread(lambda: self._window.load_url(url), "show")
        else:
            self._window.load_url(url)

    def _serve(self, server: uvicorn.Server, sock: socket.socket) -> None:
        """Run the server; when it ends without the window closing or `New`, close the window."""
        try:
            server.run(sockets=[sock])
        except BaseException:  # noqa: BLE001 - logged; the window closes below
            _log.exception("the server failed")
        finally:
            if not self._closing and server is self._server:
                _log.error("the server stopped by itself")
                self.failed = True
                self._window.destroy()

    def stop(self) -> None:
        """Stop the server after the window has closed."""
        self._closing = True
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join()


#: Builds the UI server's app for an input, whether to read its subfolders,
#: the token, what returns the ids of the window's WebView2 processes, and
#: whether the page is the desktop window's (with its title bar), the
#: window's saves of the plot's data (`ddviz.server.api_saves.SaveActions`),
#: and the file of the drawing settings opened with the input, or None.
MakeApp = Callable[
    [list[str], bool, str, Callable[[], list[int] | None], bool, object, dict | None],
    object,
]


class Preferences(Protocol):
    """The settings the Preferences dialog reads and saves (`ddviz.server.preferences.Preferences`)."""

    def state(self) -> dict:
        """Return the dialog's items and the values in effect."""

    def save(self, changes: dict) -> dict:
        """Save the changed values; return those in effect, or the error."""


def run_window(
    paths: list[str] | None,
    recursive: bool,
    make_app: MakeApp,
    label: Callable[[list[str]], str],
    has_parquet: Callable[[list[str], bool], bool],
    preferences: Preferences,
    draw_files: DrawFiles,
    recent_limits: Callable[[], tuple[int, int]],
    max_users: int,
) -> int:
    """Run the app in its own window until the window closes.

    Parameters
    ----------
    paths : list of str or None
        Parquet file or folder, or several Parquet files, to plot; None
        shows a page that asks whether to open files or a folder, then the
        OS dialog for it.
    recursive : bool
        For a folder, also read the files in its subfolders.
    make_app : callable
        Builds the ASGI app of the UI server for an input, whether to read
        its subfolders, the token that requests must carry, and what returns
        the ids of the window's WebView2 processes (for the memory in the
        footer).
    label : callable
        Names an input in the window's title
        (`ddviz.shared.inputs.input_label`; the window does not import it).
    has_parquet : callable
        Whether an input picked on the chooser has a Parquet file to read,
        given its paths and whether to read its subfolders; the chooser
        opens no folder without one
        (`ddviz.shared.inputs.has_parquet_files`; the window does not import it).
    preferences : Preferences
        The settings of the Preferences dialog, which the app menu opens on
        the chooser and on the input's page; they outlive the UI servers,
        which read the same settings.
    draw_files : DrawFiles
        Reads the files of the drawing settings opened on the chooser and
        writes those saved from the app menu
        (`ddviz.shared.drawfile.DrawFileIO`; the window does not import it).
    recent_limits : callable
        Returns the most items of the recently opened list and the days an
        item is kept (``recent.max_entries`` and ``recent.max_days`` in
        effect; the window does not import the settings).
    max_users : int
        Most Windows users who may use the app at once (``server.max_users``).

    Returns
    -------
    int
        Exit code: 0 when the run ended normally, or when the window of
        another run in this Windows session was brought to the front (the
        input given here is ignored).
    """
    # Before the window and the server: a second run opens neither. The
    # claim keeps its mutexes for the whole process.
    instance = claim(max_users)
    if instance.outcome is Outcome.FRONT:
        close_splash()
        return 0
    if instance.outcome is Outcome.IN_USE:
        show_warning(instance.message)
        return 1
    # Before the run log: a run that stops here did not end abnormally.
    runtime = choose_runtime(APP_NAME, show_warning, webview.settings)
    if runtime is None:
        return 1
    log = RunLog(app_dir(), "ddviz.log")
    try:
        if log.start():
            show_warning(
                "ddviz did not exit normally last time.\n"
                f"Log: {log.path}\n\n"
                "If the problem continues, send this log to the developer."
            )
        _log.info("using %s", runtime)
        recent = RecentFiles(app_dir() / "recent.json", recent_limits)
        if not _run(paths, recursive, make_app, label, has_parquet, preferences, draw_files, recent):
            return 1
        log.finish()
        return 0
    finally:
        log.close()


def _record(window: webview.Window) -> None:
    """Write the handle of the shown window for a second run; pywebview calls this in a thread of its own."""
    try:
        from System import Func, Int64

        form = window.native
        record_window(int(form.Invoke(Func[Int64](lambda: form.Handle.ToInt64()))))
    except Exception:  # noqa: BLE001 - logged; a second run then reports the app in use
        _log.exception("cannot record the window")


class _Api:
    """What the window's pages may call through pywebview's JS API, and nothing else of `_App`.

    The chooser calls `choose`, `forget_draw`, `forget_join`, `recent` and
    `open_recent`; the title bar's app menu (`static/js/titlebar.js`) calls
    `new`, `quit`, `version`, `settings`, `save_settings`, `recent` and
    `clear_recent` on every page, and `pick_open`, `pick_recent`,
    `open_picked`, `forget_picked`, `opened_draw_file`, `save_draw_file`,
    `save_draw_file_as` and `choose_join` (for the join dialog, `static/js/joindialog.js`) on the
    graph's.

    Parameters
    ----------
    preferences : Preferences
        The settings of the Preferences dialog.
    """

    def __init__(self, preferences: Preferences) -> None:
        self.app: _App | None = None
        self._preferences = preferences

    def choose(self, kind: str, recursive: bool) -> None:
        """Open the OS dialog for files or a folder (`_App.choose`); an input it opens loads once this call is answered."""
        with self.app.answering():
            self.app.choose(kind, bool(recursive))

    def forget_draw(self) -> None:
        """Drop the drawing settings kept for the next input (`_App.forget_draw`)."""
        self.app.forget_draw()

    def forget_join(self) -> None:
        """Open the input waiting for its table joined without the join (`_App.forget_join`), loading it once this call is answered."""
        with self.app.answering():
            self.app.forget_join()

    def recent(self) -> list[dict]:
        """Return the recently opened list (`_App.recent`)."""
        return self.app.recent()

    def clear_recent(self) -> None:
        """Empty the recently opened list (`_App.clear_recent`)."""
        self.app.clear_recent()

    def open_recent(self, entry: dict) -> None:
        """Open an item of the recently opened list on the chooser (`_App.open_recent`); an input it opens loads once this call is answered."""
        with self.app.answering():
            self.app.open_recent(entry)

    def pick_open(self, kind: str, here: dict | None) -> dict | None:
        """Pick with the OS dialog what the graph's page opens, and check it (`_App.pick_open`)."""
        return self.app.pick_open(kind, here)

    def pick_recent(self, entry: dict, here: dict | None) -> dict:
        """Check an item of the recently opened list that the graph's page opens (`_App.pick_recent`)."""
        return self.app.pick_recent(entry, here)

    def open_picked(self) -> None:
        """Open what the graph's page picked (`_App.open_picked`), once this call is answered, as `new`."""
        after_this_thread(self.app.open_picked, "open")

    def forget_picked(self) -> None:
        """Drop what the graph's page picked (`_App.forget_picked`)."""
        self.app.forget_picked()

    def opened_draw_file(self) -> str | None:
        """Return the file of the drawing settings the open input opened with (`_App.opened_draw_file`)."""
        return self.app.opened_draw_file()

    def save_draw_file(self, text: str, path: str | None) -> dict | None:
        """Save a file of the drawing settings to the graph tab's file of them, or with the OS dialog (`_App.save_draw_file`)."""
        return self.app.save_draw_file(text, path)

    def save_draw_file_as(self, text: str, path: str | None) -> dict | None:
        """Save a file of the drawing settings with the OS dialog (`_App.save_draw_file_as`)."""
        return self.app.save_draw_file_as(text, path)

    def choose_join(self, kind: str) -> list[str] | None:
        """Open the OS dialog for the table to join (`_App.choose_join`)."""
        return self.app.choose_join(kind)

    def new(self) -> None:
        """Go back to the chooser for another input (`_App.new`), once this call is answered.

        pywebview runs this in a thread of its own and then, in the same
        thread, hands the result to the page that called: `_App.new` starts
        only after that thread has ended, while the graph's page is still
        there to receive it.
        """
        after_this_thread(self.app.new, "new")

    def quit(self) -> None:
        """Close the window (`_App.quit`)."""
        self.app.quit()

    def version(self) -> str:
        """Return ddviz's version (`_App.version`)."""
        return self.app.version()

    def settings(self) -> dict:
        """Return the Preferences dialog's items and the values in effect (`Preferences.state`)."""
        return self._preferences.state()

    def save_settings(self, changes: dict) -> dict:
        """Save the values changed in the Preferences dialog (`Preferences.save`).

        The page's UI server reads the same settings, so its next tasks use
        them; the page redraws what takes them at once.
        """
        return self._preferences.save(changes)


def _run(
    paths: list[str] | None,
    recursive: bool,
    make_app: MakeApp,
    label: Callable[[list[str]], str],
    has_parquet: Callable[[list[str], bool], bool],
    preferences: Preferences,
    draw_files: DrawFiles,
    recent: RecentFiles,
) -> bool:
    """Show the window until it closes; return whether everything went well."""
    webview.settings["SHOW_DEFAULT_MENUS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    api = _Api(preferences)
    window = webview.create_window(
        TITLE,
        html=_CHOOSER if paths is None else _LOADING,
        js_api=api,
        width=1280,
        height=860,
        min_size=(800, 600),
    )
    frontend = FrontendProcesses()
    frontend.attach(window)
    window.events.shown += lambda: _record(window)
    # The window itself now shows that ddviz is starting.
    window.events.shown += close_splash
    TitleBar(CAPTION_COLORS).attach(window)
    # The plot's data is saved to Downloads without pywebview's dialog; the
    # page opens, shows or cancels the saves through the server.
    downloads = Downloads()
    downloads.attach(window)
    # While minimized, WebView2 gives back memory; the page is not seen.
    MemoryLevel().attach(window)
    app = _App(
        window,
        paths,
        recursive,
        lambda p, r, t, d: make_app(p, r, t, frontend.pids, True, downloads, d),
        label,
        has_parquet,
        draw_files,
        recent,
    )
    api.app = app
    # Before the window shows: nothing it shows reaches outside ddviz.
    OfflineGuard(lambda: app.port).attach(window)
    window.events.loaded += app.watch_drops
    # Not private: private mode deletes the WebView2 user data on every exit.
    webview.start(
        app.start,
        gui="edgechromium",
        private_mode=False,
        storage_path=str(app_dir() / "webview2"),
    )
    app.stop()
    return not app.failed
