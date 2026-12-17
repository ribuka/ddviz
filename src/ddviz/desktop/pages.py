"""The window's own pages: the chooser and the loading pages, with the title bar embedded."""

from __future__ import annotations

from pathlib import Path

from ddviz.desktop.titlebar import embedded_script, embedded_style

#: The window's title before an input is open; with one, ``ddviz - <input>``.
TITLE = "ddviz"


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


LOADING = _waiting("Starting…")

# Shown while `New` stops the open input's server, before the chooser.
CLOSING = _waiting("Closing the previous data…")

# Shown when no input was given, and after `New`: the OS has no dialog that
# picks a file or a folder, so the user first picks which (several files may be
# picked); a folder's subfolders are read only when ticked. The buttons call
# `ddviz.desktop.window._Api` through pywebview's JS API. Parquet files dropped
# from Explorer anywhere below the title bar (`#drop`) open too: the page only
# highlights while files are dragged there and keeps WebView2 from navigating
# to what is dropped anywhere; `ddviz.desktop.window._App.drop` receives the
# drop on `#drop` through pywebview's DOM events, which alone carry the files'
# full paths. A file of the drawing settings (`ddviz.shared.drawfile`), picked
# or dropped alone, opens its data with them; when the data is not found,
# `#pending` tells it until other data is picked for the settings or they are
# dropped ("Don't use the drawing settings"). When the table joined to it is
# not found, it tells that too, with "Open without the join" to open the data
# without the join. Below the notes, the recently opened list
# (`static/js/recentlist.js`), read from the window when the page loads and
# after an item is pressed, opens an item as the buttons open what they pick
# (`ddviz.desktop.window._App.open_recent`); without items, it is not shown.
# The title bar's `File` opens through the same calls
# (`window.ddvizChooserChoose`, `window.ddvizChooserOpenRecent`) and reads the
# list again after `Clear Recent` (`window.ddvizRecentChanged`). Once an input
# is to open, `ddviz.desktop.window._App._open_chosen` calls
# `window.ddvizOpening`, which covers `#drop` with the spinner and stops the
# page; nothing removes the cover, since the window never comes back to the
# page: `ddviz.desktop.window._App._open` loads the input's page, or closes the
# window when it fails.
CHOOSER = _page(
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
