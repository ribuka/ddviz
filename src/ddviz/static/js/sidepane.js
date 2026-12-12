// The window's button that folds the right column (`#side`: the plot bar and
// the legend) into a strip, and opens it again (docs/spec/zoom-pan.md, "右の欄を畳む").
// It sits in the title bar, right of every other button of the page, next to
// the OS caption buttons; a browser has no title bar and no button. Folded,
// the strip shows the plot bar's buttons in a column and no legend; the plot
// area grows by what the column gave, which app.js aggregates again once the
// size settles. The state lives in the page alone.

const TITLES = { open: "Fold the right pane", collapsed: "Open the right pane" };
const ICON =
  '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="1" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M10 3v10h4V3z" fill="currentColor"/></svg>';

// Adds the button for `side` to the window's title bar; returns it, or null
// without a title bar.
export function attachSideToggle(side) {
  const bar = document.getElementById("titlebar");
  if (bar === null) return null;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "titlebar-side";
  button.innerHTML = ICON;
  const show = () => {
    const title = side.classList.contains("collapsed") ? TITLES.collapsed : TITLES.open;
    button.title = title;
    button.setAttribute("aria-label", title);
  };
  button.addEventListener("click", () => {
    side.classList.toggle("collapsed");
    show();
  });
  show();
  bar.append(button);
  return button;
}
