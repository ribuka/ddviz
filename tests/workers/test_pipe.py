"""Tests of telling whether a pipe has something to read."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from typing import IO

import pytest

from ddviz.workers.pipe import has_input


@pytest.fixture
def pipe() -> Iterator[tuple[IO[bytes], int]]:
    """Return the read end of a new pipe as a file, and its write end's descriptor."""
    read, write = os.pipe()
    with open(read, "rb") as reader:
        yield reader, write
    # A test may have closed it already.
    with contextlib.suppress(OSError):
        os.close(write)


def test_an_empty_pipe_has_no_input(pipe: tuple[IO[bytes], int]) -> None:
    """Nothing written yet: a read would wait."""
    reader, _ = pipe
    assert has_input(reader) is False


def test_a_written_line_is_input(pipe: tuple[IO[bytes], int]) -> None:
    """A line written to the pipe is there to read, and is left in it."""
    reader, write = pipe
    os.write(write, b'{"kind": "schema"}\n')
    assert has_input(reader) is True
    assert reader.readline() == b'{"kind": "schema"}\n'


def test_a_closed_pipe_has_input(pipe: tuple[IO[bytes], int]) -> None:
    """The writer closed without writing: a read returns at once, with nothing."""
    reader, write = pipe
    os.close(write)
    assert has_input(reader) is True
    assert reader.readline() == b""
