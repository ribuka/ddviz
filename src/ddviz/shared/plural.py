"""Counts in the English of the screen.

A number with its noun, singular for one and plural otherwise
(docs/spec/ui.md, "画面の言語").
"""


def counted(count: int, singular: str, plural: str | None = None) -> str:
    """Return a count with thousands separators and its noun.

    Parameters
    ----------
    count : int
        The number.
    singular : str
        The noun for 1.
    plural : str or None
        The noun for any other count; by default `singular` + "s".

    Returns
    -------
    str
        ``"1 row"``, ``"2 rows"``, ``"0 rows"``, ``"1,234 rows"``.
    """
    noun = singular if count == 1 else (plural or f"{singular}s")
    return f"{count:,} {noun}"
