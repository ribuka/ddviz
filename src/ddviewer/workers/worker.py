"""Entry point of a Viewer's child process: a process that answers one task and exits.

Protocol, as ddviz's (`ddviz.workers.worker`): the child imports polars,
writes ``ready`` to stdout, then reads one task as a JSON line from stdin
(`ddviewer.shared.tasks`, with the pool's ``out``, unused), which
`ddviewer.compute.tasks` answers by its ``op``. It ends
with ``{"type": "done", "answer": <the answer>}`` or ``{"type": "error",
"message": <message>}``. Anything else printed goes to stderr, so stdout
carries the protocol only.
"""

from __future__ import annotations

import json
import sys
import traceback
from typing import TextIO


def _emit(out: TextIO, message: dict) -> None:
    """Write one protocol message to `out`."""
    out.write(json.dumps(message) + "\n")
    out.flush()


def main() -> int:
    """Run as a standby child until one task is answered.

    Returns
    -------
    int
        Exit code: 0 after ``done`` (or without a task), 1 after ``error``.
    """
    protocol = sys.stdout
    sys.stdout = sys.stderr

    from ddviewer.compute.tasks import answer  # imports polars

    _emit(protocol, {"type": "ready"})
    line = sys.stdin.readline()
    if not line:
        return 0
    try:
        result = answer(json.loads(line))
    except Exception as exc:  # noqa: BLE001 - every failure is reported to the UI
        traceback.print_exc()
        _emit(protocol, {"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        return 1
    _emit(protocol, {"type": "done", "answer": result})
    return 0


if __name__ == "__main__":
    sys.exit(main())
