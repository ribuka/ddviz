"""Tests of the marks of the table's reads (`ddviz.compute.readmarks`): what the process of the copy sees of the reads of other processes."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from ddviz.compute.readmarks import ReadMark, ReadWatch, marked

TIMEOUT = 30
# A process of reads that holds its mark in the directory given, says so,
# and waits to be killed in its read.
HOLDER = """
import sys, time
from pathlib import Path
from ddviz.compute.readmarks import marked
with marked(Path(sys.argv[1])):
    print("held", flush=True)
    time.sleep(600)
"""


def test_no_mark_tells_of_no_read(tmp_path: Path) -> None:
    """Without a directory of marks, or with an empty one, no read runs and none ended."""
    watch = ReadWatch(tmp_path / "reads")
    assert watch.look() == (False, False)
    (tmp_path / "reads").mkdir()
    assert watch.look() == (False, False)
    watch.close()


def test_a_read_runs_while_it_holds_its_mark_and_ends_once(tmp_path: Path) -> None:
    """While a read holds its mark, a read runs; after it, a read ended, told once; reads of two marks are told apart from none."""
    directory = tmp_path / "reads"
    watch = ReadWatch(directory)
    directory.mkdir()
    first, second = ReadMark(directory / "1"), ReadMark(directory / "2")
    assert watch.look() == (False, False)
    with first.held():
        assert watch.look() == (True, False)
        with second.held():
            assert watch.look() == (True, False)
        assert watch.look() == (True, True)
    assert watch.look() == (False, True)
    assert watch.look() == (False, False)
    for mark in (first, second):
        mark.close()
    watch.close()


def test_a_read_between_two_looks_is_told_as_ended(tmp_path: Path) -> None:
    """A read that runs whole between two looks, also the first of a mark not seen before, is a read ended at the next look."""
    directory = tmp_path / "reads"
    watch = ReadWatch(directory)
    with marked(directory):
        pass
    assert watch.look() == (False, True)
    with marked(directory):
        pass
    with marked(directory):
        pass
    assert watch.look() == (False, True)
    assert watch.look() == (False, False)
    watch.close()


def test_a_read_killed_in_its_mark_runs_no_more(tmp_path: Path) -> None:
    """A process killed while its read holds its mark (a newer read or a cancel) leaves no read running: the OS releases the lock."""
    directory = tmp_path / "reads"
    watch = ReadWatch(directory)
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(directory)], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline() == "held\n"
        assert watch.look() == (True, False)
    finally:
        holder.kill()
        holder.wait(TIMEOUT)
        holder.stdout.close()
    deadline = time.monotonic() + TIMEOUT
    while watch.look()[0]:
        assert time.monotonic() < deadline, "the killed read still runs"
        time.sleep(0.01)
    watch.close()
