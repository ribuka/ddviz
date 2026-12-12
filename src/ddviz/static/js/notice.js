// The status bar's message, with an icon for errors and warnings, and the
// toasts at the top right that tell of an error (Issue #31) or of a save of
// the plot's data (Issue #182, #194).

// How long a toast stays: an error, and a notice that something went well.
const TOAST_MS = { error: 10000, success: 7000 };
const MAX_TOASTS = 3;
// The exit of a closing toast; the same as `.toast-leaving` in app.css.
const EXIT_MS = 150;

// Returns the message of an error response: its `detail` when it is JSON
// (FastAPI's errors), else the text itself; an empty text is `HTTP <status>`
// when `status` is given.
export function errorText(text, status) {
  try {
    const detail = JSON.parse(text).detail;
    if (typeof detail === "string") return detail;
  } catch {
    // Not JSON: the text itself.
  }
  return text === "" && status !== undefined ? `HTTP ${status}` : text;
}

// The status bar's message: plain, or an error with its icon and a toast.
export class StatusLine {
  constructor(element, toasts) {
    this.element = element;
    this.toasts = toasts;
    this.held = false;
  }

  // Keeps the error shown: plain messages are dropped until `release`. A
  // failed plot holds its error while the page restores the drawn state.
  hold() {
    this.held = true;
  }

  release() {
    this.held = false;
  }

  // Shows a plain message (progress, rows), dropping an earlier error's look.
  show(text) {
    if (this.held) return;
    this.element.classList.remove("notice-error");
    this.element.textContent = text;
    // The bar shows one line; a long message ends in "…" (app.css).
    this.element.title = text;
  }

  // Shows an error with its icon, and tells of it in a toast too.
  error(text) {
    const message = `Error: ${text}`;
    this.element.classList.add("notice-error");
    this.element.textContent = message;
    this.element.title = message;
    this.toasts.show(message);
  }
}

// The stack of toasts at the top right: errors (`role="alert"`, with the
// error's look) and plain notices of a success (`role="status"`). Each closes
// by its button or by itself after a while (TOAST_MS); the same message again
// replaces its toast.
//
// The timer stops while the pointer is on the toast or the window is hidden,
// and goes on with the time left (Issue #46). A closing toast plays its exit
// (`.toast-leaving` in app.css) and leaves the DOM after EXIT_MS; until then
// it no longer counts as shown and cannot be closed again.
export class Toasts {
  constructor(container) {
    this.container = container;
    document.addEventListener("visibilitychange", () => {
      for (const toast of this.shown()) this.resume(toast);
    });
  }

  // Shows the toasts above the modal `dialog` while it is open, their
  // buttons usable (Issue #379): a modal dialog makes the rest of the page
  // inert, even a popover shown above it, so the stack moves into the
  // dialog and back to its place once the dialog closes.
  over(dialog) {
    if (dialog.contains(this.container)) return;
    const place = document.createComment("toasts");
    this.container.before(place);
    dialog.append(this.container);
    dialog.addEventListener(
      "close",
      () => {
        place.replaceWith(this.container);
      },
      { once: true },
    );
  }

  // The toasts that are not leaving, oldest first.
  shown() {
    return [...this.container.querySelectorAll(".toast:not(.toast-leaving)")];
  }

  show(text, kind = "error") {
    for (const old of this.shown()) {
      if (old.dataset.text === text) this.close(old);
    }
    const message = document.createElement("span");
    message.className = "toast-text";
    message.textContent = text;
    const toast = this.add(message, kind);
    toast.dataset.text = text;
  }

  // Shows a toast of a save of the plot's data (`saves.js`) with `content`:
  // it stays until `settle` while the save goes on, and `onClose` is called
  // when it closes (by its button, or pushed out by newer toasts) — the save
  // goes on. Same texts never replace it. Returns the toast.
  hold(content, onClose) {
    const toast = this.add(content, "success", Infinity);
    toast.classList.add("toast-save");
    toast.onClose = onClose;
    return toast;
  }

  // Gives a held toast its end's look (`kind`) and lets it leave after the
  // time of that kind. Returns false when it has closed already.
  settle(toast, kind) {
    if (!toast.isConnected || toast.classList.contains("toast-leaving")) return false;
    toast.classList.toggle("notice-error", kind === "error");
    toast.classList.toggle("toast-success", kind !== "error");
    toast.setAttribute("role", kind === "error" ? "alert" : "status");
    clearTimeout(toast.timer);
    toast.timer = undefined;
    toast.left = TOAST_MS[kind];
    this.resume(toast);
    return true;
  }

  // Adds a toast of `kind` holding `content` and a close button, which
  // leaves after `ms` (never for Infinity); the oldest go past MAX_TOASTS.
  add(content, kind, ms = TOAST_MS[kind]) {
    const toast = document.createElement("div");
    toast.className = kind === "error" ? "toast notice-error" : "toast toast-success";
    toast.setAttribute("role", kind === "error" ? "alert" : "status");
    const close = document.createElement("button");
    close.type = "button";
    close.className = "toast-close";
    close.title = "Close";
    close.setAttribute("aria-label", "Close");
    close.textContent = "×";
    close.addEventListener("click", () => this.close(toast));
    toast.append(content, close);
    toast.left = ms;
    toast.hovered = false;
    toast.addEventListener("mouseenter", () => {
      toast.hovered = true;
      this.resume(toast);
    });
    toast.addEventListener("mouseleave", () => {
      toast.hovered = false;
      this.resume(toast);
    });
    this.container.append(toast);
    this.resume(toast);
    const shown = this.shown();
    for (const extra of shown.slice(0, Math.max(0, shown.length - MAX_TOASTS))) this.close(extra);
    return toast;
  }

  // Runs the toast's timer, or stops it while it is hovered or the window is
  // hidden, keeping the time left. A toast held (Infinity) has none.
  resume(toast) {
    if (toast.timer !== undefined) {
      clearTimeout(toast.timer);
      toast.timer = undefined;
      toast.left -= performance.now() - toast.started;
    }
    if (toast.hovered || document.hidden || toast.left === Infinity) return;
    toast.started = performance.now();
    toast.timer = setTimeout(() => this.close(toast), Math.max(0, toast.left));
  }

  close(toast) {
    if (toast.classList.contains("toast-leaving")) return;
    clearTimeout(toast.timer);
    toast.timer = undefined;
    toast.classList.add("toast-leaving");
    setTimeout(() => toast.remove(), EXIT_MS);
    toast.onClose?.();
  }
}

// Tells in a toast how the desktop window's save of the plot's data ended
// (`ddviz.desktop.downloads`): `{saved: <the name saved under>}`, or
// `{error: <why>}`. For a save the page does not know (`saves.js` shows the
// others in their own toasts).
export function showSaveResult(toasts, result) {
  if (result.saved !== undefined) {
    toasts.show(`Saved to Downloads (${result.saved})`, "success");
  } else {
    toasts.show(`Could not save: ${result.error}`);
  }
}
