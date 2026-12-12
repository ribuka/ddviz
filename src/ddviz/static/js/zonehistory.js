// The history of the columns each zone of the builder held: the columns
// that left a zone (replaced, removed, moved away), newest first, up to
// HISTORY_SIZE a zone, each column once, with the settings the zone kept
// for it (`columnsettings.js`), so that a column picked from the history
// comes back with them. Only the page holds it: it is in no drawing
// settings, and a reload drops it (docs/spec/ui-state.md, "欄の履歴"). A copy
// (`copy`) keeps it as it was, for an edit rolled back.

export const HISTORY_SIZE = 5;

export class ZoneHistory {
  // The entries of each role, `{name, settings}`, newest first.
  #roles = new Map();

  // Puts `name` first in the history of `role`, with `settings` (null for
  // none): a column already there moves first, taking the new settings,
  // and the oldest beyond HISTORY_SIZE is dropped.
  add(role, name, settings) {
    const entries = (this.#roles.get(role) ?? []).filter((entry) => entry.name !== name);
    entries.unshift({ name, settings });
    this.#roles.set(role, entries.slice(0, HISTORY_SIZE));
  }

  // Returns the names of the history of `role` offered to put back, newest
  // first: without those in `placed` (the columns on the zone now) and
  // those `available(name)` says the data no longer has.
  names(role, placed, available) {
    return (this.#roles.get(role) ?? [])
      .map((entry) => entry.name)
      .filter((name) => !placed.includes(name) && available(name));
  }

  // Returns a copy of the history, which later additions to either leave
  // as it is.
  copy() {
    const copy = new ZoneHistory();
    for (const [role, entries] of this.#roles) copy.#roles.set(role, entries.slice());
    return copy;
  }

  // Returns the settings kept with `name` in the history of `role`, or null.
  settings(role, name) {
    return this.#roles.get(role)?.find((entry) => entry.name === name)?.settings ?? null;
  }
}
