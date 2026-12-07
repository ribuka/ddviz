/*
 * The dialog of the added columns (docs/viewer-spec.md, "加工"): the
 * transforms in the order made (`GET /api/transforms`), each with its
 * columns, its kind and what made it, and a Remove button (`DELETE
 * /api/transforms/<id>`).
 */
import { failureText, refusalText, send } from "/static/transform_send.js";

const LIST_URL = "/api/transforms";
const NONE = "No columns added.";

// How each kind of transform is shown: its name, and the text of what made
// it from its listing (`GET /api/transforms`).
export const KINDS = {
  expression: { label: "Expression", text: (transform) => transform.expr },
  duplicate: {
    label: "Duplicates",
    text: (transform) => `${transform.subset.join(", ")} (${transform.labels.join(" / ")})`,
  },
  join: { label: "Join", text: joinText },
};

// Returns what made a join: the joined table's path, and its keys
// (`<table's column> = <joined table's column>`) or that it is by rows.
export function joinText({ path, by, keys }) {
  if (by === "rows") {
    return `${path} (by rows)`;
  }
  return `${path} (by keys: ${keys.map(({ left, right }) => `${left} = ${right}`).join(", ")})`;
}

// Returns a new element of `tag` with `attributes` and `text`.
function element(tag, attributes = {}, text = "") {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

// Returns the row of a transform of the listing, its Remove button marked
// with its id.
export function transformRow(transform) {
  const kind = KINDS[transform.kind] ?? { label: transform.kind, text: () => "" };
  const row = element("li", { class: "viewer-added-row", "data-id": String(transform.id) });
  const what = element("div", { class: "viewer-added-what" });
  what.append(
    element("span", { class: "viewer-added-columns" }, transform.columns.join(", ")),
    element("span", { class: "viewer-added-kind" }, kind.label),
  );
  const made = element("code", { class: "viewer-added-text" }, kind.text(transform));
  const remove = element("button", { type: "button", "data-action": "remove", "data-id": String(transform.id) }, "Remove");
  row.append(what, made, remove);
  return row;
}

// The dialog: open() lists the transforms. `changed()` is called after one
// is removed, the list then read again. A refusal (another transform reads
// it, or one runs) is told below the list.
export class AddedColumnsDialog {
  constructor({ changed }) {
    this.changed = changed;
    this.dialog = element("dialog", { class: "viewer-transform-dialog viewer-added-dialog", "aria-label": "Added columns" });
    this.list = element("ul", { class: "viewer-added-list" });
    this.problem = element("p", { class: "viewer-transform-problem", role: "status" });
    const close = element("button", { type: "button", "data-action": "close" }, "Close");
    const buttons = element("div", { class: "viewer-transform-buttons" });
    buttons.append(close);
    this.dialog.append(element("h2", {}, "Added columns"), this.list, this.problem, buttons);
    document.body.append(this.dialog);
    close.addEventListener("click", () => this.dialog.close());
    this.list.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-action='remove']");
      if (button) this.remove(Number(button.dataset.id));
    });
  }

  // Shows the dialog with the transforms listed; returns nothing.
  async open() {
    this.problem.textContent = "";
    this.list.replaceChildren();
    this.dialog.showModal();
    await this.load();
  }

  // Lists the transforms, or tells why it cannot; returns nothing.
  async load() {
    let answer;
    try {
      answer = await send("GET", LIST_URL);
    } catch (error) {
      this.problem.textContent = failureText(error);
      return;
    }
    if (answer.status !== 200) {
      this.problem.textContent = refusalText(answer);
      return;
    }
    const { transforms } = answer.data;
    this.list.replaceChildren(...transforms.map(transformRow));
    if (transforms.length === 0) {
      this.list.append(element("li", { class: "viewer-added-none" }, NONE));
    }
  }

  // Removes the transform `id`; lists them again and calls `changed` when
  // removed, else tells why. Returns nothing.
  async remove(id) {
    const buttons = [...this.list.querySelectorAll("button")];
    buttons.forEach((button) => (button.disabled = true));
    this.problem.textContent = "";
    let answer;
    try {
      answer = await send("DELETE", `${LIST_URL}/${id}`);
    } catch (error) {
      answer = { failure: failureText(error) };
    }
    buttons.forEach((button) => (button.disabled = false));
    if (answer.status === 204) {
      await this.load();
      this.changed();
      return;
    }
    this.problem.textContent = answer.failure ?? refusalText(answer);
  }
}
