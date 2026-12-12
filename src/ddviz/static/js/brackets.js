// The brackets of a field of code (a textarea, as the expression of a flag:
// docs/spec/flags.md, "式のフラグ"): which bracket matches which, strings and
// comments not counted, and the layer behind the field that marks the
// bracket next to the caret with its match, and every bracket matching none.

const OPENING = { "(": ")", "[": "]", "{": "}" };
const CLOSING = { ")": "(", "]": "[", "}": "{" };

// Returns the offset just past the string literal of `text` starting at `at`
// (its quote), escapes skipped; when it is not closed, the end of its line
// (of the text, for a triple-quoted one), as ddviz.shared.flagexpr reads it.
function skipString(text, at) {
  const quote = text[at];
  const triple = quote.repeat(3);
  if (text.startsWith(triple, at)) {
    let i = at + 3;
    while (i < text.length && !text.startsWith(triple, i)) i += text[i] === "\\" ? 2 : 1;
    return Math.min(i + 3, text.length);
  }
  let i = at + 1;
  while (i < text.length && text[i] !== quote && text[i] !== "\n") i += text[i] === "\\" ? 2 : 1;
  return i < text.length && text[i] === quote ? i + 1 : i;
}

// Returns the offset in `text` where what starts at `at` ends when it is a
// string literal or a comment (whose brackets are not counted), else `at`.
function skipped(text, at) {
  if (text[at] === '"' || text[at] === "'") return skipString(text, at);
  if (text[at] !== "#") return at;
  const end = text.indexOf("\n", at);
  return end < 0 ? text.length : end;
}

// Returns the brackets of `text`: `pairs`, each bracket's offset to that of
// its match, and `lone`, the offsets of those matching none (an opening one
// left open, a closing one with no opening one or of another kind).
export function bracketPairs(text) {
  const pairs = new Map();
  const lone = [];
  const opened = [];
  let i = 0;
  while (i < text.length) {
    const next = skipped(text, i);
    if (next !== i) {
      i = next;
      continue;
    }
    const char = text[i];
    if (char in OPENING) opened.push(i);
    else if (char in CLOSING) {
      if (opened.length && text[opened.at(-1)] === CLOSING[char]) {
        const open = opened.pop();
        pairs.set(open, i).set(i, open);
      } else lone.push(i);
    }
    i++;
  }
  return { pairs, lone: [...lone, ...opened].sort((a, b) => a - b) };
}

// Returns the brackets of `text` to mark with the selection `start`–`end`:
// `matched`, the bracket just before the caret (else just after) and its
// match, none when there is a selection; `lone`, those matching none.
export function bracketMarks(text, start, end) {
  const { pairs, lone } = bracketPairs(text);
  let matched = [];
  if (start === end) {
    // The bracket next to the caret is chosen first; it may match none.
    const near = [start - 1, start].find((at) => at >= 0 && "()[]{}".includes(text[at] ?? "x"));
    if (pairs.has(near)) matched = [near, pairs.get(near)].sort((a, b) => a - b);
  }
  return { matched, lone };
}

// The layer behind a textarea that marks its brackets: the same text in the
// same font, transparent, with a background behind each bracket marked. The
// field is wrapped in a `.code-field`, the layer before it. The text has
// room after it (`.code-backdrop-text`), so that the layer, without
// scrollbars, scrolls as far as the field.
export class BracketLayer {
  constructor(field) {
    this.field = field;
    this.layer = Object.assign(document.createElement("div"), { className: "code-backdrop" });
    this.layer.setAttribute("aria-hidden", "true");
    this.text = Object.assign(document.createElement("div"), { className: "code-backdrop-text" });
    this.layer.append(this.text);
    this.wrap = Object.assign(document.createElement("div"), { className: "code-field" });
    this.wrap.append(this.layer);
    for (const type of ["input", "scroll"]) field.addEventListener(type, () => this.refresh());
    document.addEventListener("selectionchange", () => {
      if (document.activeElement === field) this.refresh();
    });
  }

  // Puts the field in its wrapper, in its place, and returns the wrapper.
  mount() {
    this.wrap.append(this.field);
    this.refresh();
    return this.wrap;
  }

  // Draws the marks of the field's text and selection again, scrolled as
  // the field is.
  refresh() {
    const { value, selectionStart, selectionEnd } = this.field;
    const { matched, lone } = bracketMarks(value, selectionStart, selectionEnd);
    const marks = new Map([...matched.map((at) => [at, "bracket-match"]), ...lone.map((at) => [at, "bracket-lone"])]);
    const parts = [];
    let from = 0;
    for (const at of [...marks.keys()].sort((a, b) => a - b)) {
      parts.push(document.createTextNode(value.slice(from, at)));
      parts.push(Object.assign(document.createElement("span"), { className: marks.get(at), textContent: value[at] }));
      from = at + 1;
    }
    // A last line break keeps a line of its own, as in the field.
    parts.push(document.createTextNode(`${value.slice(from)} `));
    this.text.replaceChildren(...parts);
    this.layer.scrollTop = this.field.scrollTop;
    this.layer.scrollLeft = this.field.scrollLeft;
  }
}
