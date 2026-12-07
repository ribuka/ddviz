"""Tests of the local port that Chrome opens."""

from __future__ import annotations

import socket

import pytest

from ddcommon.desktop import ports
from ddcommon.desktop.ports import RESTRICTED_PORTS, browsable, browsable_socket


def _record_sockets(monkeypatch: pytest.MonkeyPatch) -> list[socket.socket]:
    """Record every socket `browsable_socket` makes, in order."""
    made: list[socket.socket] = []
    real = socket.socket

    def make(*args: object, **kwargs: object) -> socket.socket:
        sock = real(*args, **kwargs)
        made.append(sock)
        return sock

    monkeypatch.setattr(ports.socket, "socket", make)
    return made


def test_a_refused_port_is_picked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The socket returned is bound to the port judged third; the two refused ones are closed."""
    asked: list[int] = []

    def first_two_refused(port: int) -> bool:
        # The third is accepted whatever the OS picked: a real refused port
        # there would make the test fail by chance.
        asked.append(port)
        return len(asked) > 2

    made = _record_sockets(monkeypatch)
    monkeypatch.setattr(ports, "browsable", first_two_refused)
    sock = browsable_socket()
    try:
        assert len(asked) == 3
        assert sock.getsockname() == ("127.0.0.1", asked[2])
        assert made[2] is sock
        assert [s.fileno() for s in made[:2]] == [-1, -1]
    finally:
        sock.close()


def test_every_port_refused_raises_with_no_socket_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After 20 refused ports it stops with `OSError`, every socket closed."""
    made = _record_sockets(monkeypatch)
    monkeypatch.setattr(ports, "browsable", lambda port: False)
    with pytest.raises(OSError, match="no port that Chrome accepts after 20 attempts"):
        browsable_socket()
    assert len(made) == 20
    assert all(s.fileno() == -1 for s in made)


def test_the_ports_chrome_refused_are_in_the_list() -> None:
    """The 19 refused ports from 1024 include 2049 and 1720, which Chrome refused in E2E runs."""
    assert {p for p in RESTRICTED_PORTS if p >= 1024} == {
        1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000,
        6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080,
    }
    assert not browsable(2049)
    assert not browsable(1720)
    assert browsable(2050)
