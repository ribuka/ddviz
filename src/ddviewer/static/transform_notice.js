/*
 * The message shown once above the table after a transform (docs/viewer-spec.md,
 * "加工"): one line of text and a close button. The page clears it when the
 * next transform starts or one is removed; the transforms' dialogs give the
 * text (a flag of duplicates tells how to filter its rows).
 */

// Returns a new element of `tag` with `attributes` and `text`.
function element(tag, attributes = {}, text = "") {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

// Fills `container` (hidden until a message) with the text and its close
// button. Returns `{show(text), clear()}`: `show` replaces the message,
// `clear` hides it.
export function mountTransformNotice(container) {
  const text = element("span", { class: "viewer-notice-text" });
  const close = element("button", { type: "button", class: "viewer-notice-close", "aria-label": "Close", title: "Close" }, "×");
  container.setAttribute("role", "status");
  container.append(text, close);
  container.hidden = true;

  function clear() {
    container.hidden = true;
    text.textContent = "";
  }
  close.addEventListener("click", clear);
  return {
    show(message) {
      text.textContent = message;
      container.hidden = false;
    },
    clear,
  };
}
