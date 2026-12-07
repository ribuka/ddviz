/*
 * The Viewer's Transform menu (docs/viewer-spec.md, "加工"): the toolbar's
 * `Transform` button and its items, each of which opens the dialog of a
 * transform. It works over HTTP only, so the window and a browser (--port)
 * both show it. While a transform runs, the items that start one are off.
 */

// Returns a new element of `tag` with `attributes` and `text`.
function element(tag, attributes, text = "") {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

// Builds the button and its menu in `container`. `items` lists, in their
// order, `{name, text, open}` (`open()` is called when it is picked) and the
// string "separator" for a line between items. Returns `{setRunning(on)}`:
// while `on`, every item is off.
export function mountTransformMenu(container, items) {
  const root = element("div", { class: "viewer-transform" });
  const button = element(
    "button",
    { type: "button", class: "viewer-transform-button", "aria-haspopup": "menu", "aria-expanded": "false" },
    "Transform",
  );
  const list = element("div", { class: "viewer-transform-list", role: "menu" });
  list.hidden = true;
  const buttons = [];
  for (const item of items) {
    if (item === "separator") {
      list.append(element("div", { class: "viewer-transform-separator", role: "separator" }));
      continue;
    }
    const made = element("button", { type: "button", role: "menuitem", "data-item": item.name }, item.text);
    made.addEventListener("click", () => {
      close();
      item.open();
    });
    buttons.push(made);
    list.append(made);
  }
  root.append(button, list);
  container.append(root);
  let running = false;

  function close() {
    list.hidden = true;
    button.setAttribute("aria-expanded", "false");
  }
  function open() {
    for (const made of buttons) {
      made.disabled = running;
    }
    list.hidden = false;
    button.setAttribute("aria-expanded", "true");
    list.querySelector("button:not(:disabled)")?.focus();
  }
  button.addEventListener("click", () => (list.hidden ? open() : close()));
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
  return {
    setRunning(on) {
      running = Boolean(on);
      for (const made of buttons) {
        made.disabled = running;
      }
    },
  };
}
