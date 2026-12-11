"""Entry point of a worker: a process that runs one task and exits, or, started with `REUSE`, task after task.

Protocol: the worker imports polars, writes ``ready`` to
stdout, then reads one task as a JSON line from stdin. While running it writes
JSON lines to stdout (``progress``, then ``done`` or ``error``). Anything else
printed goes to stderr, so stdout carries the protocol only.

While it waits for its first task, the worker imports the modules of the
tasks (`ddviz.compute.tasks.run.preload`), and stops once the task is in
stdin (`ddviz.workers.pipe.has_input`): a task given while the worker starts
waits only for the modules it uses.

A worker of a pool that reuses its workers (`WorkerPool` with ``reuse``, the
``tableread`` pool's: `ddviz.server.broker`) is started with `REUSE` among
its arguments: after ``done`` or ``error`` it reads the next task, until
stdin is closed.
"""

from __future__ import annotations

import json
import sys
import traceback
from collections.abc import Callable, Sequence
from typing import TextIO

from ddviz.workers.pipe import has_input

#: The argument that makes the worker run task after task.
REUSE = "--reuse"


def _emitter(out: TextIO) -> Callable[[dict], None]:
    """Return a function that writes one protocol message to `out`."""

    def emit(message: dict) -> None:
        out.write(json.dumps(message) + "\n")
        out.flush()

    return emit


def main(argv: Sequence[str] | None = None) -> int:
    """Run as a standby worker until one task is done, or with `REUSE` until stdin is closed.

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
    emit = _emitter(protocol)

    from ddviz.compute.tasks.run import preload, run_task  # imports polars

    emit({"type": "ready"})
    preload(lambda: has_input(sys.stdin))
    while line := sys.stdin.readline():
        done = _run(line, run_task, emit)
        if not reuse:
            return 0 if done else 1
    return 0


def _run(line: str, run_task: Callable[[dict, Callable[[dict], None]], None], emit: Callable[[dict], None]) -> bool:
    """Run one task, writing ``done`` or ``error``; return whether it was ``done``."""
    try:
        run_task(json.loads(line), emit)
    except Exception as exc:  # noqa: BLE001 - every failure is reported to the UI
        traceback.print_exc()
        emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        return False
    emit({"type": "done"})
    return True


if __name__ == "__main__":
    sys.exit(main())
