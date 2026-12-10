/*
 * The line above the table that tells the expression filtering its rows
 * (docs/viewer-spec.md, "行のフィルタ"): `Rows filtered by: <expression>`
 * with Edit and Clear, shown as long as the filter is in use. It sits above
 * the message shown once (transform_notice.js).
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

// Returns the line's text for the expression `text`.
export function filterText(text) {
  return `Rows filtered by: ${text}`;
}

// Fills `container` (hidden until a filter) with the text and its Edit and
// Clear buttons, which call `edit()` and `clear()`. Returns `{show(text),
// hide()}`: `show` tells the expression in use (the whole of it in the
// text's title), `hide` hides the line.
export function mountRowFilter(container, { edit, clear }) {
  const text = element("span", { class: "viewer-row-filter-text" });
  const editButton = element("button", { type: "button", "data-action": "edit" }, "Edit");
  const clearButton = element("button", { type: "button", "data-action": "clear" }, "Clear");
  container.setAttribute("role", "status");
  container.append(text, editButton, clearButton);
  container.hidden = true;
  editButton.addEventListener("click", () => edit());
  clearButton.addEventListener("click", () => clear());
  return {
    show(expression) {
      text.textContent = filterText(expression);
      text.title = expression;
      container.hidden = false;
    },
    hide() {
      container.hidden = true;
      text.textContent = "";
      text.title = "";
    },
  };
}
