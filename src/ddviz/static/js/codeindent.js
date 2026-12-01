// Tab and Shift+Tab in a field of code (a textarea, as the expression of a
// flag: docs/spec.md, "式のフラグ"): the edit of the text that indents or
// outdents, and the keys that make it. An edit goes through the browser's
// editing, so that Ctrl+Z takes it back in one step.

// One step of indentation.
export const INDENT = "    ";

// Returns the offset where the line holding `offset` of `text` starts.
function lineStart(text, offset) {
  return text.lastIndexOf("\n", offset - 1) + 1;
}

// Returns the offset where the line holding `offset` of `text` ends (its
// "\n", or the end of the text).
function lineEnd(text, offset) {
  const end = text.indexOf("\n", offset);
  return end < 0 ? text.length : end;
}

// Returns how many spaces (at most one step) start `line`.
function leading(line) {
  let count = 0;
  while (count < INDENT.length && line[count] === " ") count++;
  return count;
}

// Returns the edit of the lines of `text` from `first` to `last` (offsets in
// them): each indented, or outdented by at most one step; the lines are
// selected after.
function linesEdit(text, first, last, outdent) {
  const from = lineStart(text, first);
  const to = lineEnd(text, last);
  const lines = text.slice(from, to).split("\n");
  const insert = lines.map((line) => (outdent ? line.slice(leading(line)) : INDENT + line)).join("\n");
  return { from, to, insert, selection: [from, from + insert.length] };
}

// Returns the edit Tab (or Shift+Tab when `outdent`) makes of `text` with
// the selection `start`–`end`: `{from, to, insert, selection}`, the range
// replaced, what replaces it and the selection after; null when nothing
// changes. A selection over lines (one ending at the start of a line leaves
// that line out) indents or outdents each line; else Tab puts one step in
// place of the selection, and Shift+Tab outdents the line of the caret.
export function indentEdit(text, start, end, outdent) {
  const last = end > start && lineStart(text, end) === end ? end - 1 : end;
  const edit = text.slice(start, last).includes("\n") || outdent ? linesEdit(text, start, last, outdent) : null;
  if (!edit) return { from: start, to: end, insert: INDENT, selection: [start + INDENT.length, start + INDENT.length] };
  if (edit.insert === text.slice(edit.from, edit.to)) return null;
  if (text.slice(start, last).includes("\n")) return edit;
  // Shift+Tab within one line: the caret keeps its place in the text.
  const removed = edit.to - edit.from - edit.insert.length;
  const caret = (offset) => Math.max(offset - removed, edit.from);
  return { ...edit, selection: [caret(start), caret(end)] };
}

// Replaces the range of `edit` in `field` through the browser's editing (one
// step of undo, and an `input` event), then selects as `edit` says.
function apply(field, edit) {
  field.setSelectionRange(edit.from, edit.to);
  const done = edit.insert ? document.execCommand("insertText", false, edit.insert) : document.execCommand("delete");
  if (!done) {
    field.setRangeText(edit.insert, edit.from, edit.to, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  field.setSelectionRange(...edit.selection);
}

// Makes Tab indent and Shift+Tab outdent in `field` (without Ctrl, Alt or
// Meta, and not while composing), instead of moving the focus.
export function attachIndent(field) {
  field.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    event.preventDefault();
    const edit = indentEdit(field.value, field.selectionStart, field.selectionEnd, event.shiftKey);
    if (edit) apply(field, edit);
  });
}
