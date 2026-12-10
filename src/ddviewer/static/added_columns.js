/*
 * The columns the transforms added (docs/viewer-spec.md, "加工"), from the
 * listing of the transforms (`GET /api/transforms`, in the order made, each
 * with its columns, its kind and what made it): which transform added a
 * column, and the line an added column's item of the column index adds to
 * its title.
 */

// How each kind of transform is told: its name, and the text of what made
// it from its listing.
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

// Returns the line of an added column's index item: `<kind>: <what made
// it>` of the transform that added it.
export function describeTransform(transform) {
  const kind = KINDS[transform.kind] ?? { label: transform.kind, text: () => "" };
  return `${kind.label}: ${kind.text(transform)}`;
}

// Returns the transform that added each column, by the column's name.
export function transformsByColumn(transforms) {
  const found = new Map();
  for (const transform of transforms) {
    for (const column of transform.columns) {
      found.set(column, transform);
    }
  }
  return found;
}
