// Matching of text against the keywords of a search input, in the page: the
// same rule as `ddviz.shared.keywords` on the server. The input splits on
// white space into lower-cased keywords, and a value matches when its
// lower-cased text holds every keyword, in any order and literally.

// Returns the lower-cased keywords of a search input; none for an empty or
// blank input.
export function keywords(query) {
  return query.toLowerCase().split(/\s+/).filter(Boolean);
}

// Returns whether the lower-cased `value` contains every keyword of `words`
// (`keywords`) literally; true when there is none.
export function matches(value, words) {
  const text = value.toLowerCase();
  return words.every((w) => text.includes(w));
}
