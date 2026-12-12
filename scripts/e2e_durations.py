"""Write `tests/e2e/durations.json`, the seconds of each E2E test, from a local run's durations.

The file is for dealing CI's E2E shards by recorded seconds. That deal was
tried and not adopted (Issue #598, `docs/spec/development.md` "E2E テスト"): nothing reads
the file now; it is kept for a retry (`.agents/docs/e2e.md`).

Run ``uv run -m pytest -m e2e --durations=0 --durations-min=0 -q``, save its
output to a file, then ``uv run scripts/e2e_durations.py <the file>``. Each
test's seconds are its setup, call and teardown added up, to 2 decimals; the
file lists the node ids in order and ends with a newline. Local and CI speeds
differ, but a deal uses only the ratios.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

DURATIONS = Path(__file__).resolve().parents[1] / "tests" / "e2e" / "durations.json"
# A line of pytest's "slowest durations": `12.34s call     tests/e2e/test_x.py::test_y[chromium]`.
DURATION_LINE = re.compile(r"^\s*(\d+(?:\.\d+)?)s (?:setup|call|teardown)\s+(\S.*?)\s*$")


def durations(text: str) -> dict[str, float]:
    """Return the seconds of each test in pytest's ``--durations`` output `text`, setup, call and teardown added up, to 2 decimals."""
    seconds: dict[str, float] = defaultdict(float)
    for line in text.splitlines():
        match = DURATION_LINE.match(line)
        if match:
            seconds[match.group(2)] += float(match.group(1))
    return {nodeid: round(total, 2) for nodeid, total in seconds.items()}


def write(seconds: dict[str, float], path: Path) -> None:
    """Write `seconds` to `path` as JSON, the node ids in order, with a newline at the end."""
    path.write_text(json.dumps(seconds, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str], path: Path = DURATIONS) -> int:
    """Write `path` from the pytest output file named in `argv`; return 1, with the reason on stderr, when it cannot be read or holds no duration."""
    if len(argv) != 1:
        print("usage: uv run scripts/e2e_durations.py <pytest output file>", file=sys.stderr)
        return 1
    try:
        text = Path(argv[0]).read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    seconds = durations(text)
    if not seconds:
        print(f"error: no duration in {argv[0]}: run pytest with --durations=0 --durations-min=0", file=sys.stderr)
        return 1
    write(seconds, path)
    print(f"wrote {len(seconds)} tests to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
