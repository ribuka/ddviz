// ddviz's title bar: the app menu (…) and the title, in the row of the OS
// caption buttons (docs/spec/architecture.md, "アプリメニュー"). The row's geometry and
// its style are static/common's (/common/caption.js, which the page loads before
// this script, and /common/titlebar.css).
//
// A plain script without imports: the desktop embeds it in its own pages
// (the chooser, the loading page), which the UI server does not serve. It
// draws only under <html class="desktop">, which the desktop's pages and the
// UI server started by the window (`create_app(desktop=True)`) carry, so the
// page in a browser (`--port`) has no title bar. It must run once <body>
// exists and before the page's content, so the row is there from the first
// paint: the first child of <body>.
//
// `<html data-screen>` says which screen this is: `New` is enabled on
// "graph" only, `Preferences…` on "chooser" and "graph" (not while starting
// or closing the data, "loading"). `Open files…`, `Open folder…` and
// `Open Recent` (a third level: the newest items of the recently opened
// list, `More…` with all of them in recentlist.js's dialog, and
// `Clear Recent`) are enabled on "chooser" and "graph". On the chooser they
// open as its own buttons and list do (`window.ddvizChooserChoose`,
// `window.ddvizChooserOpenRecent` of the chooser's page); on the graph the
// window picks and checks what to open first, the user confirms leaving the
// graph, and the window opens it from the chooser (`openFromGraph`); a file
// of the drawing settings of the graph's data opens in a new graph tab
// instead, without asking (`window.ddvizOpenDrawTab` of app.js); what
// cannot open is told in the page's toast (`window.ddvizShowError` of
// app.js). `Save drawing settings` (Ctrl+S) and `Save drawing settings as…`
// (Ctrl+Shift+S, both keys taken by the page, drawfilekeys.js) are enabled on
// "graph" while the page can save its drawing settings
// (`window.ddvizCanSaveDrawFile` of app.js: a figure drawn, no plot in
// flight), whose file the page gives (`window.ddvizDrawFile`); the window
// writes it to the file of the graph tab shown (`window.ddvizTabFile`), or
// where the user picks, which becomes the tab's file.
// `Save table as Parquet…` is enabled on "graph", where the data is loaded,
// while the page can open its dialog (`window.ddvizCanSaveTable` of app.js),
// which it opens (`window.ddvizOpenSaveTable`): the whole table, with or
// without a figure, saved as the plot's data is.
// `Data → Join…` (Ctrl+J, which the page takes) is enabled on "graph" while
// the page can open its join dialog (`window.ddvizCanJoin` of app.js), which
// it opens (`window.ddvizOpenJoin`); the dialog's OS dialogs come through
// `window.ddvizChooseJoin`. `Data → Flag by expression…` (Ctrl+Shift+J,
// which the page takes) is enabled on "graph" while the page can open its
// dialog (`window.ddvizCanFlagExpression`), which it opens
// (`window.ddvizOpenFlagExpression`). `Data → Flag duplicates…` (no
// shortcut) is enabled alike (`window.ddvizCanFlagDuplicates`) and opens
// the dialog of a flag of duplicates (`window.ddvizOpenFlagDuplicates`).
// `Data → Exclude flagged rows from
// auto range`, after a separator, is a check item enabled on "graph": it
// shows whether the page leaves the flagged rows out of the automatic ranges
// (`window.ddvizRangeExclude` of app.js) and switches it
// (`window.ddvizToggleRangeExclude`). The commands go to the window through
// pywebview's JS API, called from `call` alone. `Preferences…` opens the
// dialog of preferences.js, which the page loads before this script; on the
// graph's page the dialog then calls `window.ddvizApplySettings` (app.js).
// The graph's page also opens it from the activity bar's gear
// (activitybar.js) through `window.ddvizOpenPreferences`.
(() => {
  const root = document.documentElement;
  if (!root.classList.contains("desktop")) return;

  const MENU = [
    {
      label: "File",
      items: [
        { command: "new", label: "New" },
        { command: "open-files", label: "Open files…" },
        { command: "open-folder", label: "Open folder…" },
        { command: "open-recent", label: "Open Recent", items: () => recentItems() },
        { separator: true },
        { command: "save-draw-file", label: "Save drawing settings", shortcut: "Ctrl+S" },
        { command: "save-draw-file-as", label: "Save drawing settings as…", shortcut: "Ctrl+Shift+S" },
        { command: "save-table", label: "Save table as Parquet…" },
        { command: "quit", label: "Quit" },
      ],
    },
    { label: "Edit", items: [{ command: "preferences", label: "Preferences…" }] },
    {
      label: "Data",
      items: [
        { command: "join", label: "Join…", shortcut: "Ctrl+J" },
        { command: "flag-expression", label: "Flag by expression…", shortcut: "Ctrl+Shift+J" },
        { command: "flag-duplicates", label: "Flag duplicates…" },
        { separator: true },
        { command: "range-exclude", label: "Exclude flagged rows from auto range", checked: () => Boolean(window.ddvizRangeExclude?.()) },
      ],
    },
    { label: "Help", items: [{ command: "version", label: "Version" }] },
  ];
  const NEW_CONFIRM = "This discards all tabs and returns to the Parquet file selection.";
  const NEW_DISCARD = "Discard and Start Over";
  const NEW_CANCEL = "Cancel";
  const OPEN_DISCARD = "Discard and Open";
  const CLEAR_CONFIRM = "Clear the list of recently opened items?";
  const CLEAR = "Clear";
  // How many of the recently opened items `Open Recent` lists; `More…` has all.
  const RECENT_SHOWN = 10;

  // The window's API, once pywebview has injected it.
  const api = new Promise((resolve) => {
    const ready = () => resolve(window.pywebview.api);
    if (window.pywebview?.api?.quit) ready();
    else window.addEventListener("pywebviewready", ready, { once: true });
  });

  // Calls the window's `name` (`ddviz.desktop.window._Api`); the only place
  // that reaches pywebview.
  async function call(name, ...args) {
    return (await api)[name](...args);
  }

  // The join dialog's `Files…` and `Folder…` (joindialog.js): the paths
  // chosen with the OS dialog, `kind` `"files"` or `"folder"`, or null.
  window.ddvizChooseJoin = (kind) => call("choose_join", kind);

  const onGraph = () => root.dataset.screen === "graph";
  const onChooserOrGraph = () => onGraph() || root.dataset.screen === "chooser";
  const canSaveDrawFile = () => onGraph() && Boolean(window.ddvizCanSaveDrawFile?.());
  // When a command is enabled; one not here always is.
  const ENABLED = {
    new: onGraph,
    "open-files": onChooserOrGraph,
    "open-folder": onChooserOrGraph,
    "open-recent": onChooserOrGraph,
    "save-draw-file": canSaveDrawFile,
    "save-draw-file-as": canSaveDrawFile,
    "save-table": () => onGraph() && Boolean(window.ddvizCanSaveTable?.()),
    join: () => onGraph() && Boolean(window.ddvizCanJoin?.()),
    "flag-expression": () => onGraph() && Boolean(window.ddvizCanFlagExpression?.()),
    "flag-duplicates": () => onGraph() && Boolean(window.ddvizCanFlagDuplicates?.()),
    "range-exclude": () => onGraph() && Boolean(window.ddvizToggleRangeExclude),
    preferences: onChooserOrGraph,
  };

  // Returns whether `command` is enabled now.
  function enabled(command) {
    return Object.hasOwn(ENABLED, command) ? ENABLED[command]() : true;
  }

  // Puts the row first in <body>: `…` and the page's title. The graph's
  // screen shows no title but the place of its tabs (tabstrip.js, which
  // app.js fills); the data's name stays in the OS window's title and in
  // the title of `…`. Returns `…`.
  function titleBar() {
    const bar = document.createElement("header");
    bar.id = "titlebar";
    const menuButton = document.createElement("button");
    menuButton.type = "button";
    menuButton.className = "titlebar-menu";
    menuButton.textContent = "…";
    menuButton.title = onGraph() ? `Menu - ${document.title}` : "Menu";
    menuButton.setAttribute("aria-label", "Menu");
    menuButton.setAttribute("aria-haspopup", "menu");
    menuButton.setAttribute("aria-expanded", "false");
    const title = document.createElement(onGraph() ? "div" : "span");
    if (onGraph()) {
      title.className = "titlebar-tabs";
    } else {
      title.className = "titlebar-title";
      title.textContent = document.title;
    }
    bar.append(menuButton, title);
    document.body.prepend(bar);
    return menuButton;
  }

  const button = titleBar();

  // The open menu and its submenus, the menu first: each popup with the item
  // that opened it (null for the menu). Empty while closed.
  let levels = [];

  // Returns an item; with `checked` (true or false), a check item
  // (`role="menuitemcheckbox"`) with ✓ before its label while checked.
  function menuItem(label, disabled, checked = null) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "titlebar-item";
    item.setAttribute("role", checked === null ? "menuitem" : "menuitemcheckbox");
    item.textContent = label;
    item.disabled = disabled;
    if (checked !== null) {
      item.setAttribute("aria-checked", String(checked));
      const check = document.createElement("span");
      check.className = "titlebar-check";
      check.setAttribute("aria-hidden", "true");
      check.textContent = checked ? "✓" : "";
      item.prepend(check);
    }
    return item;
  }

  function panel() {
    const element = document.createElement("div");
    element.className = "titlebar-popup";
    element.setAttribute("role", "menu");
    document.body.append(element);
    return element;
  }

  function items(element) {
    return Array.from(element.querySelectorAll(".titlebar-item:not(:disabled)"));
  }

  // Returns the item of `entry` in the popup at `depth`: one that opens its
  // `items` beside it, or that runs its `command` (a name or a function).
  // `disabled`, `missing` (grayed) and `title` are those of the recently
  // opened items.
  function entryItem(entry, depth) {
    const disabled = entry.disabled ?? !enabled(entry.command);
    const item = menuItem(entry.label, disabled, entry.checked?.() ?? null);
    if (entry.title) item.title = entry.title;
    if (entry.missing) item.classList.add("missing");
    if (entry.shortcut) {
      const keys = document.createElement("span");
      keys.className = "titlebar-shortcut";
      keys.textContent = entry.shortcut;
      item.append(keys);
    }
    if (entry.items) {
      item.classList.add("has-submenu");
      item.setAttribute("aria-haspopup", "menu");
      item.setAttribute("aria-expanded", "false");
      item.addEventListener("click", () => openSubmenu(item, entry.items, depth + 1));
    } else {
      item.addEventListener("click", () => run(entry.command));
    }
    return item;
  }

  // Fills the popup at `depth` with `entries` and their separators.
  function fill(element, entries, depth) {
    for (const entry of entries) {
      if (entry.separator) {
        const line = document.createElement("div");
        line.className = "titlebar-separator";
        line.setAttribute("role", "separator");
        element.append(line);
      } else {
        element.append(entryItem(entry, depth));
      }
    }
  }

  function openMenu() {
    closeAll(false);
    const menu = panel();
    levels = [{ element: menu, parent: null }];
    fill(menu, MENU, 0);
    const box = button.getBoundingClientRect();
    menu.style.left = `${box.left}px`;
    menu.style.top = `${box.bottom}px`;
    button.setAttribute("aria-expanded", "true");
    items(menu)[0]?.focus();
  }

  // Opens the popup at `depth` beside `item`, with `entries` or what the
  // function `entries` resolves to: on the right of its parent popup, or on
  // the left when the right has no room.
  async function openSubmenu(item, entries, depth) {
    closeFrom(depth, false);
    const list = typeof entries === "function" ? await entries() : entries;
    // The menu may have closed, or another submenu opened, meanwhile.
    if (levels.length !== depth || !levels[depth - 1].element.contains(item)) return;
    const element = panel();
    levels.push({ element, parent: item });
    item.setAttribute("aria-expanded", "true");
    fill(element, list, depth);
    const box = item.getBoundingClientRect();
    const outer = levels[depth - 1].element.getBoundingClientRect();
    const width = element.offsetWidth;
    const left = outer.right + width <= innerWidth ? outer.right : outer.left - width;
    element.style.left = `${Math.max(0, left)}px`;
    element.style.top = `${box.top}px`;
    // Without an enabled item (an empty `Open Recent`), the popup itself takes
    // the focus, so that ← and Escape close it alone.
    element.tabIndex = -1;
    (items(element)[0] ?? element).focus();
  }

  // Closes the popups from `depth` down; with `focusParent`, the focus goes
  // to the item that opened the first of them.
  function closeFrom(depth, focusParent) {
    if (levels.length <= depth) return;
    const closed = levels.splice(depth);
    for (const level of closed) {
      level.element.remove();
      level.parent?.setAttribute("aria-expanded", "false");
    }
    if (focusParent) closed[0].parent?.focus();
  }

  function closeAll(focusButton) {
    if (levels.length > 0) {
      closeFrom(0, false);
      button.setAttribute("aria-expanded", "false");
    }
    if (focusButton) button.focus();
  }

  // Moves the focus by `step` among the enabled items of `element`.
  function move(element, step) {
    const list = items(element);
    if (list.length === 0) return;
    const at = list.indexOf(document.activeElement);
    list[(at + step + list.length) % list.length].focus();
  }

  button.addEventListener("click", () => {
    if (levels.length === 0) openMenu();
    else closeAll(true);
  });

  document.addEventListener(
    "keydown",
    (event) => {
      if (levels.length === 0) return;
      // The popup with the focus: the deepest that has it, else the menu.
      const depth = Math.max(0, levels.findLastIndex((l) => l.element.contains(document.activeElement)));
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        move(levels[depth].element, event.key === "ArrowDown" ? 1 : -1);
      } else if (event.key === "ArrowRight") {
        if (!document.activeElement.classList.contains("has-submenu")) return;
        document.activeElement.click();
      } else if (event.key === "ArrowLeft" && depth > 0) {
        closeFrom(depth, true);
      } else if (event.key === "Escape") {
        if (depth > 0) closeFrom(depth, true);
        else closeAll(true);
      } else if (event.key === "Tab") {
        closeAll(true);
      } else {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
    },
    true,
  );

  document.addEventListener(
    "pointerdown",
    (event) => {
      if (levels.length === 0) return;
      const inside = [button, ...levels.map((l) => l.element)].some((e) => e.contains(event.target));
      if (!inside) closeAll(false);
    },
    true,
  );

  // The commands the page carries out (app.js), whose dialog takes the focus.
  const PAGE_COMMANDS = {
    "save-table": () => window.ddvizOpenSaveTable(),
    join: () => window.ddvizOpenJoin(),
    "flag-expression": () => window.ddvizOpenFlagExpression(),
    "flag-duplicates": () => window.ddvizOpenFlagDuplicates(),
  };

  // The commands the title bar carries out; it gives the focus back to `…`
  // after them, unless something else took it.
  const COMMANDS = {
    new: async () => {
      const choice = await ask(NEW_CONFIRM, [NEW_DISCARD, NEW_CANCEL], NEW_CANCEL, NEW_DISCARD);
      if (choice === NEW_DISCARD) await call("new");
    },
    "open-files": () => openFiles("file"),
    "open-folder": () => openFiles("folder"),
    "save-draw-file": () => saveDrawFile("save_draw_file"),
    "save-draw-file-as": () => saveDrawFile("save_draw_file_as"),
    "recent-clear": () => clearRecent(),
    "range-exclude": () => window.ddvizToggleRangeExclude(),
    quit: () => call("quit"),
    version: async () => ask(`ddviz ${await call("version")}`, ["OK"], "OK"),
  };

  // Closes the menu and carries out `command`: a name, or a function of an
  // item made for the moment (the recently opened items).
  async function run(command) {
    closeAll(false);
    if (typeof command === "function") {
      await command();
    } else if (Object.hasOwn(PAGE_COMMANDS, command)) {
      PAGE_COMMANDS[command]();
      return;
    } else if (command === "preferences") {
      await preferences();
      button.focus();
      return;
    } else {
      await COMMANDS[command]();
    }
    if (document.activeElement === document.body) button.focus();
  }

  // The items of `Open Recent`, read from the window each time it opens: the
  // newest items, then `More…` and `Clear Recent`, disabled without items.
  async function recentItems() {
    const entries = await call("recent");
    const shown = entries.slice(0, RECENT_SHOWN).map((entry) => ({
      label: entry.name,
      title: entry.paths.join("\n"),
      missing: entry.missing,
      disabled: false,
      command: () => openRecent(entry),
    }));
    const none = entries.length === 0;
    if (none) shown.push({ label: "No recently opened items", disabled: true });
    return [
      ...shown,
      { separator: true },
      { label: "More…", disabled: none, command: () => moreRecent(entries) },
      { label: "Clear Recent", disabled: none, command: "recent-clear" },
    ];
  }

  // `More…`: all the items in recentlist.js's dialog; the one pressed opens.
  async function moreRecent(entries) {
    const entry = await window.ddvizRecentList.dialog(entries);
    if (entry !== null) await openRecent(entry);
  }

  // `Clear Recent`, once confirmed; the chooser reads its list again.
  async function clearRecent() {
    const choice = await ask(CLEAR_CONFIRM, [CLEAR, NEW_CANCEL], NEW_CANCEL, CLEAR);
    if (choice !== CLEAR) return;
    await call("clear_recent");
    window.ddvizRecentChanged?.();
  }

  // `Open files…` (`kind` "file") and `Open folder…` ("folder").
  async function openFiles(kind) {
    if (root.dataset.screen === "chooser") await window.ddvizChooserChoose(kind);
    else await openFromGraph((here) => call("pick_open", kind, here));
  }

  // Opens an item of the recently opened list.
  async function openRecent(entry) {
    if (root.dataset.screen === "chooser") await window.ddvizChooserOpenRecent(entry);
    else await openFromGraph((here) => call("pick_recent", entry, here));
  }

  // Opens from the graph what `pick` has the window pick and check, given
  // the graph's data and tabs (`window.ddvizDrawHere`): nothing when the OS
  // dialog was closed; what cannot open is told and the graph stays; a file
  // of the drawing settings of the graph's data opens in a new tab; else
  // the user confirms leaving every tab before the window opens it from the
  // chooser.
  async function openFromGraph(pick) {
    const here = (await window.ddvizDrawHere?.()) ?? null;
    const picked = await pick(here);
    if (picked === null) return;
    if (picked.error !== undefined) {
      window.ddvizShowError(picked.error);
      return;
    }
    if (picked.tab !== undefined) {
      await window.ddvizOpenDrawTab(picked.tab);
      return;
    }
    const choice = await ask(picked.confirm, [OPEN_DISCARD, NEW_CANCEL], NEW_CANCEL, OPEN_DISCARD);
    await call(choice === OPEN_DISCARD ? "open_picked" : "forget_picked");
  }

  // Saves the graph's drawing settings through the window's `name`:
  // `save_draw_file` (to the file of the graph tab shown, else where the
  // user picks) or `save_draw_file_as` (where the user picks). The page
  // (app.js) gives the file's content and the tab's file, read as the save
  // starts, which becomes the file written; it shows the result.
  async function saveDrawFile(name) {
    const file = window.ddvizTabFile();
    let result;
    try {
      const text = await window.ddvizDrawFile();
      if (text === null) return;
      result = await call(name, text, file.path);
    } catch (error) {
      result = { error: error?.message ?? String(error) };
    }
    if (result?.path) file.saved(result.path);
    window.ddvizDrawFileSaved(result);
  }

  // Opens the Preferences dialog with the values in effect; it saves
  // through the window and, on the graph's page, redraws through app.js.
  // Resolves once it is closed.
  async function preferences() {
    let state;
    try {
      state = await call("settings");
    } catch (error) {
      await ask(`Could not read the settings: ${error?.message ?? error}`, ["OK"], "OK");
      return;
    }
    await window.ddvizPreferences.open({
      state,
      save: (changes) => call("save_settings", changes),
      apply: window.ddvizApplySettings,
    });
  }

  // What the graph's page calls.
  Object.assign(window, {
    ddvizOpenPreferences: preferences,
    // The file of the drawing settings the graph's input opened with, its
    // first tab's file (app.js), or null.
    ddvizOpenedDrawFile: () => call("opened_draw_file"),
    // Ctrl+S and Ctrl+Shift+S (drawfilekeys.js).
    ddvizSaveDrawFile: () => saveDrawFile("save_draw_file"),
    ddvizSaveDrawFileAs: () => saveDrawFile("save_draw_file_as"),
  });

  // Shows `text` with `labels` as buttons and the focus on `initial`; the
  // button labelled `danger`, if given, is drawn red as an action that cannot
  // be undone. Resolves to the label chosen, or null on Esc.
  function ask(text, labels, initial, danger) {
    return new Promise((resolve) => {
      const backdrop = document.createElement("div");
      backdrop.className = "titlebar-backdrop";
      const box = document.createElement("div");
      box.className = "titlebar-dialog";
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-modal", "true");
      const message = document.createElement("p");
      message.textContent = text;
      const row = document.createElement("div");
      row.className = "titlebar-dialog-buttons";
      const buttons = labels.map((label) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = label;
        if (label === danger) b.classList.add("danger");
        b.addEventListener("click", () => done(label));
        return b;
      });
      row.append(...buttons);
      box.append(message, row);
      backdrop.append(box);
      document.body.append(backdrop);
      const keys = (event) => {
        if (event.key === "Escape") {
          done(null);
        } else if (event.key === "Tab") {
          const at = buttons.indexOf(document.activeElement);
          const step = event.shiftKey ? -1 : 1;
          buttons[(at + step + buttons.length) % buttons.length].focus();
        } else {
          return;
        }
        event.preventDefault();
        event.stopPropagation();
      };
      document.addEventListener("keydown", keys, true);
      buttons[labels.indexOf(initial)].focus();

      function done(label) {
        document.removeEventListener("keydown", keys, true);
        backdrop.remove();
        resolve(label);
      }
    });
  }
})();
