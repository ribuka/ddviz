"""Natural order of text: runs of digits compare by value (``2`` before ``10``).

Used for the files of a folder (through `polars_helpers.utils.list_parquet_files`,
whose key this is) and for the levels of a categorical column (legend, bands,
panels, filter cards), so that both follow the same order.
"""

from __future__ import annotations

from polars_helpers.utils import natural_keys


def natural_key(text: str) -> tuple:
    """Return the sort key of a text in natural order.

    Parameters
    ----------
    text : str
        The text, such as a level name or a column name.

    Returns
    -------
    tuple
        Its runs of text (without case) and of decimal digits (by value,
        any length, Unicode digits too), digits before text at the same
        place (`polars_helpers.utils.natural_keys`); the text itself last,
        so that the order is total (``A`` and ``a``, ``01`` and ``1`` keep
        a fixed order).
    """
    return (natural_keys(text.casefold()), text)
