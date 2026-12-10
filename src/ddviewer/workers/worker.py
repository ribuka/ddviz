"""Entry point of a Viewer's child process: a process that answers one task and exits, or, started with `REUSE`, task after task.

Protocol, as ddviz's (`ddviz.workers.worker`): the child imports polars,
writes ``ready`` to stdout, then reads one task as a JSON line from stdin
(`ddviewer.shared.tasks`, with the pool's ``out``, unused), which
`ddviewer.compute.tasks` answers by its ``op``. It ends
with ``{"type": "done", "answer": <the answer>}`` or ``{"type": "error",
"message": <message>}``. Anything else printed goes to stderr, so stdout
carries the protocol only.

A child of a pool that reuses its children (`WorkerPool` with ``reuse``)
is started with `REUSE` among its arguments: after ``done`` or ``error`` it
reads the next task, until stdin is closed.
"""

from __future__ import annotations

import json
import sys
import traceback
from collections.abc import Callable, Sequence
from typing import TextIO

#: The argument that makes the child answer task after task.
REUSE = "--reuse"


def _emit(out: TextIO, message: dict) -> None:
    """Write one protocol message to `out`."""
    out.write(json.dumps(message) + "\n")
    out.flush()


def main(argv: Sequence[str] | None = None) -> int:
    """Run as a standby child until one task is answered, or with `REUSE` until stdin is closed.

    Parameters
    ----------
    argv : sequence of str or None
        The arguments; None reads ``sys.argv``.

    Returns
    -------
    int
        Exit code: 0 after ``done`` (or without a task), 1 after ``error``;
        with `REUSE`, 0 once stdin is closed.
    """
    reuse = REUSE in (sys.argv[1:] if argv is None else argv)
    protocol = sys.stdout
    sys.stdout = sys.stderr

    from ddviewer.compute.tasks import answer  # imports polars

    _emit(protocol, {"type": "ready"})
    while line := sys.stdin.readline():
        answered = _answer(protocol, answer, line)
        if not reuse:
            return 0 if answered else 1
    return 0


def _answer(protocol: TextIO, answer: Callable[[dict], dict], line: str) -> bool:
    """Answer one task, writing ``done`` or ``error``; return whether it was ``done``."""
    try:
        result = answer(json.loads(line))
    except Exception as exc:  # noqa: BLE001 - every failure is reported to the UI
        traceback.print_exc()
        _emit(protocol, {"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        return False
    _emit(protocol, {"type": "done", "answer": result})
    return True


if __name__ == "__main__":
    sys.exit(main())
