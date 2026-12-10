// The geometry of the window's caption row, which the page's title bar
// takes (docs/spec.md, "アプリメニュー"; ddviz and the Viewer share it).
//
// A plain script without imports: the windows embed it in their own pages
// (ddviz's chooser and loading page, the Viewer's start screen), which no
// server serves. It runs only under <html class="desktop">, the pages the
// window shows, and must run before the page's content is drawn.
//
// `window.ddvizCaption` is [buttons' width, row's height] in physical
// pixels, set by the window (`ddcommon.desktop.titlebar.geometry_script`)
// when the document was created, or later for a page loaded before the
// window knew it (`window.ddvizCaptionChanged`). This sets them as
// `--caption-buttons-width` and `--caption-row`; titlebar.css hides the page
// until then (`caption-known`), so the row does not change height under the
// page. A window that never tells it (off Windows) shows the defaults after
// a second.
(() => {
  const root = document.documentElement;
  if (!root.classList.contains("desktop")) return;

  function applyCaption() {
    const caption = window.ddvizCaption;
    if (!caption) return;
    root.style.setProperty("--caption-buttons-width", `${caption[0] / devicePixelRatio}px`);
    root.style.setProperty("--caption-row", `${caption[1] / devicePixelRatio}px`);
    root.classList.add("caption-known");
  }
  window.ddvizCaptionChanged = applyCaption;
  applyCaption();
  setTimeout(() => root.classList.add("caption-known"), 1000);
})();
