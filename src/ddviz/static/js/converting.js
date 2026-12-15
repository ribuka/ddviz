// Writes the overlay shown while columns are converted, compared or joined
// (`#converting`): the stage and the column's number on the first line, the
// column's name on the second, then the bar. Showing and hiding the overlay
// stays with the page (`app.js`).

// The first line of a progress of the conversion of columns on first use
// (`{done, total}`, stage `"convert"`).
export function convertingText(message) {
  return `Converting columns on first use (${message.done + 1} / ${message.total})`;
}

// Writes a progress (`{done, total, column}`) into the overlay `root`: `text`
// on the first line, the column's name (whole in its title, as the line may
// cut it) on the second, and the bar at `done` of `total`.
export function showProgress(root, message, text) {
  root.querySelector("#converting-text").textContent = text;
  const column = root.querySelector("#converting-column");
  column.textContent = message.column;
  column.title = message.column;
  const bar = root.querySelector("#converting-bar");
  bar.max = message.total;
  bar.value = message.done;
}

// Writes the join of a file of the drawing settings into the overlay `root`:
// `Joining…`, no column, and a bar with no value (indeterminate).
export function showJoining(root) {
  root.querySelector("#converting-text").textContent = "Joining…";
  const column = root.querySelector("#converting-column");
  column.textContent = "";
  column.removeAttribute("title");
  root.querySelector("#converting-bar").removeAttribute("value");
}
