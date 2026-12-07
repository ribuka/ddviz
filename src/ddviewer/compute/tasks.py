"""What answers each task a child gets, by its ``op`` (`ddviewer.shared.tasks`).

The child's entry point (`ddviewer.workers.worker`) hands every task here:
it may not import `ddviewer.shared`, so the tasks are told apart on this
side.
"""

from __future__ import annotations

from collections.abc import Callable

from ddviewer.compute import duplicates, join, table, transforms
from ddviewer.shared.tasks import (
    DUPLICATE_WRITE,
    EXPRESSION_CHECK,
    EXPRESSION_WRITE,
    JOIN,
    JOIN_SOURCE,
    OPS,
    SAVE,
)

#: What answers each ``op`` other than the table's.
_ANSWERS: dict[str, Callable[[dict], dict]] = {
    EXPRESSION_CHECK: transforms.check_expression_types,
    EXPRESSION_WRITE: transforms.write_expression_column,
    DUPLICATE_WRITE: duplicates.write_duplicate_flag,
    JOIN_SOURCE: join.read_joined_table,
    JOIN: join.join_table,
    SAVE: transforms.save_table,
}


def answer(data: dict) -> dict:
    """Return the answer of a task.

    Parameters
    ----------
    data : dict
        The task as JSON, with its ``op``.

    Returns
    -------
    dict
        ``{"response": ...}`` or ``{"error": <message>}``.

    Raises
    ------
    ValueError
        If ``op`` names no task.
    """
    op = data["op"]
    if op in OPS:
        return table.answer(data)
    if op not in _ANSWERS:
        raise ValueError(f"unknown task: {op!r}")
    return _ANSWERS[op](data)
