/*
 * The Viewer's menu (the "…" button) of the .parquet association: each time
 * it opens it asks the window which items are on, sends the item picked to
 * the window (pywebview's JS API, ddviewer.desktop.window._Api; only the
 * window has it) and tells the result in a dialog of the page. The table's
 * page and the start screen (which inlines this file) mount it.
 */

const ASSOCIATED = ".parquet files now open in ddviewer.";
const OTHER_CHOICE =
  "Windows still opens them with the app chosen before. To change it, right-click a .parquet file, " +
  'choose "Open with", pick ddviewer and check "Always".';
const REMOVED = "The .parquet association of ddviewer was removed.";
const FAILED = "Could not change the .parquet association: ";

// The items, in their order: their text and what each calls on the window's API.
const ITEMS = [
  { name: "associate", text: "Associate .parquet files with ddviewer", call: (api) => api.associate() },
  { name: "remove", text: "Remove .parquet association", call: (api) => api.dissociate() },
];

// Returns the dialog's text for the answer of `associate()` (`name`
// "associate") or `dissociate()`: `{error}` holds the OS's error, and
// `{other_choice}` the app Windows still opens .parquet with.
export function resultMessage(name, answer) {
  if (answer.error) {
    return FAILED + answer.error;
  }
  if (name !== "associate") {
    return REMOVED;
  }
  return answer.other_choice ? `${ASSOCIATED}\n${OTHER_CHOICE}` : ASSOCIATED;
}

// Returns a new element of `tag` with `attributes` and `text`.
function element(tag, attributes, text = "") {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

// Returns the result dialog (OK, or Esc, closes it), added to the body.
function resultDialog() {
  const dialog = element("dialog", { class: "viewer-menu-dialog" });
  const form = element("form", { method: "dialog" });
  form.append(element("button", { type: "submit" }, "OK"));
  dialog.append(element("p", { class: "viewer-menu-message" }), form);
  document.body.append(dialog);
  return dialog;
}

// Shows `message` in `dialog`; returns nothing.
function tell(dialog, message) {
  dialog.querySelector(".viewer-menu-message").textContent = message;
  dialog.showModal();
}

// Turns the items on as the window's `state` says (all off without one),
// with the reason they are off outside ddviewer.exe as their tooltip;
// returns nothing.
function applyState(buttons, state) {
  const on = { associate: Boolean(state?.can_associate), remove: Boolean(state?.can_remove) };
  for (const [name, button] of Object.entries(buttons)) {
    button.disabled = !on[name];
    button.title = state?.unavailable ?? "";
  }
}

// Asks the window for the menu's state; returns it, or null when it cannot.
async function readState(api) {
  try {
    return (await api()?.association_state()) ?? null;
  } catch {
    return null;
  }
}

// Calls the item on the window and returns the dialog's text for its answer.
async function run(item, api) {
  try {
    return resultMessage(item.name, await item.call(api()));
  } catch (error) {
    return FAILED + String(error?.message ?? error);
  }
}

// Builds the button and its menu in `container` and the result dialog in the
// body; `api` returns the window's API (undefined outside the window).
// Returns nothing.
export function mountAssociationMenu(container, api = () => window.pywebview?.api) {
  const root = element("div", { class: "viewer-menu" });
  const button = element(
    "button",
    { type: "button", class: "viewer-menu-button", title: "Menu", "aria-label": "Menu", "aria-haspopup": "menu", "aria-expanded": "false" },
    "…",
  );
  const list = element("div", { class: "viewer-menu-list", role: "menu" });
  list.hidden = true;
  const buttons = {};
  for (const item of ITEMS) {
    buttons[item.name] = element("button", { type: "button", role: "menuitem", "data-item": item.name }, item.text);
    list.append(buttons[item.name]);
  }
  root.append(button, list);
  container.append(root);
  const dialog = resultDialog();

  const close = () => {
    list.hidden = true;
    button.setAttribute("aria-expanded", "false");
  };
  const open = async () => {
    applyState(buttons, null);
    list.hidden = false;
    button.setAttribute("aria-expanded", "true");
    const state = await readState(api);
    if (!list.hidden) {
      applyState(buttons, state);
      list.querySelector("button:not(:disabled)")?.focus();
    }
  };
  button.addEventListener("click", () => (list.hidden ? open() : close()));
  for (const item of ITEMS) {
    buttons[item.name].addEventListener("click", async () => {
      close();
      tell(dialog, await run(item, api));
    });
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !list.hidden) {
      close();
      button.focus();
    }
  });
  document.addEventListener("pointerdown", (event) => {
    if (!list.hidden && !root.contains(event.target)) {
      close();
    }
  });
}
