// The list of what was opened recently (docs/spec/ui-state.md, "最近開いたもの"):
// the chooser shows it below its notes, and the graph's `File → Open Recent →
// More…` in a dialog. Each row names an item, with its paths and when it was
// last opened below; items not found when last picked are grayed. A box above
// filters the rows by name and paths as the user types, on the page alone.
//
// A plain script without imports, as preferences.js: the desktop embeds it
// in its chooser, which the UI server does not serve, and the graph's page
// loads it. It only defines `window.ddvizRecentList`; the items are those of
// the window (`ddviz.desktop.window._App.recent`): `{ kind, paths,
// recursive, opened_at, missing, name }`.
//
//   build(entries, pick) returns the list's element; pressing a row calls
//   `pick(entry)`.
//   dialog(entries) shows the list in a modal dialog and resolves to the
//   entry pressed, or null on Escape, Cancel or a press outside.
(() => {
  const TITLE = "Recently opened";
  const FILTER = "Filter by name or path";
  const CANCEL = "Cancel";

  // When an item was last opened, `2026-12-16 14:30`, from its local time
  // with its offset (`2026-12-16T14:30:05+09:00`).
  function when(openedAt) {
    return `${openedAt.slice(0, 10)} ${openedAt.slice(11, 16)}`;
  }

  // Where an item is: its path, or the first of several and how many more.
  function where(paths) {
    return paths.length > 1 ? `${paths[0]} and ${paths.length - 1} more` : paths[0];
  }

  // Whether `entry`'s name or any of its paths has `text`, whatever the case.
  function matches(entry, text) {
    const wanted = text.trim().toLowerCase();
    return [entry.name, ...entry.paths].some((t) => t.toLowerCase().includes(wanted));
  }

  // Returns the row of `entry`, a button that calls `pick(entry)`.
  function row(entry, pick) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "recent-row";
    button.classList.toggle("missing", entry.missing);
    button.title = entry.paths.join("\n");
    const name = document.createElement("span");
    name.className = "recent-name";
    name.textContent = entry.name;
    const detail = document.createElement("span");
    detail.className = "recent-detail";
    const path = document.createElement("span");
    path.className = "recent-path";
    path.textContent = where(entry.paths);
    const time = document.createElement("span");
    time.className = "recent-time";
    time.textContent = when(entry.opened_at);
    detail.append(path, time);
    button.append(name, detail);
    button.addEventListener("click", () => pick(entry));
    item.append(button);
    return item;
  }

  // Returns the list's element: the filter box above the rows of `entries`.
  function build(entries, pick) {
    const element = document.createElement("div");
    element.className = "recent-list";
    const filter = document.createElement("input");
    filter.type = "search";
    filter.className = "recent-filter";
    filter.placeholder = FILTER;
    filter.setAttribute("aria-label", FILTER);
    const rows = document.createElement("ul");
    rows.className = "recent-rows";
    const items = entries.map((entry) => row(entry, pick));
    rows.append(...items);
    filter.addEventListener("input", () => {
      entries.forEach((entry, i) => {
        items[i].hidden = !matches(entry, filter.value);
      });
    });
    element.append(filter, rows);
    return element;
  }

  // Shows the list in a modal dialog, the focus in its filter box.
  function dialog(entries) {
    return new Promise((resolve) => {
      // `titlebar-backdrop`: the page's keys leave a dialog's keys alone
      // (undo.js, `keyTaken`), as the title bar's own dialogs.
      const backdrop = document.createElement("div");
      backdrop.className = "titlebar-backdrop recent-backdrop";
      const box = document.createElement("div");
      box.className = "recent-dialog";
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-modal", "true");
      box.setAttribute("aria-label", TITLE);
      const heading = document.createElement("h2");
      heading.className = "recent-title";
      heading.textContent = TITLE;
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "recent-cancel";
      cancel.textContent = CANCEL;
      cancel.addEventListener("click", () => done(null));
      const buttons = document.createElement("div");
      buttons.className = "recent-buttons";
      buttons.append(cancel);
      const list = build(entries, (entry) => done(entry));
      box.append(heading, list, buttons);
      backdrop.append(box);
      backdrop.addEventListener("pointerdown", (event) => {
        if (event.target === backdrop) done(null);
      });
      // Escape closes; Tab and Shift+Tab go round the filter box, the rows shown
      // and Cancel, never to the page behind.
      const keys = (event) => {
        if (event.key === "Escape") {
          done(null);
        } else if (event.key === "Tab") {
          const stops = Array.from(box.querySelectorAll("input, button")).filter((e) => !e.closest("[hidden]"));
          const at = stops.indexOf(document.activeElement);
          const step = event.shiftKey ? -1 : 1;
          stops[(at + step + stops.length) % stops.length].focus();
        } else {
          return;
        }
        event.preventDefault();
        event.stopPropagation();
      };
      document.addEventListener("keydown", keys, true);
      document.body.append(backdrop);
      list.querySelector(".recent-filter").focus();

      function done(entry) {
        document.removeEventListener("keydown", keys, true);
        backdrop.remove();
        resolve(entry);
      }
    });
  }

  window.ddvizRecentList = { build, dialog };
})();
