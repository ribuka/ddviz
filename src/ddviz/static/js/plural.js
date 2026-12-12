// Counts in the English of the screen: a number with its noun, singular for
// one and plural otherwise ("画面の言語" in docs/spec/ui.md).

// Returns `count` with thousands separators and its noun: `singular` for 1,
// `plural` (by default `singular` + "s") for any other count ("1 row",
// "2 rows", "0 rows").
export function counted(count, singular, plural = `${singular}s`) {
  return `${count.toLocaleString("en-US")} ${count === 1 ? singular : plural}`;
}
