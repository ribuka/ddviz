"""A local port that Chrome (and WebView2, which is Chromium) will open.

Chromium refuses some ports with `net::ERR_UNSAFE_PORT`. A socket bound to
port 0 gets any port of the OS's dynamic range, and on a PC whose range was
changed to start at 1024 that may be one of them (Issue #434): the window's
page, or an E2E test's page, then fails to load. `browsable_socket` binds
port 0 again until the port is one Chrome accepts.
"""

from __future__ import annotations

import socket

# Chromium's `kRestrictedPorts` (`net/base/port_util.cc`), with 4190 and 6679
# of the Fetch standard's bad ports, which Chromium's main lacked when this
# was compared (2026-12-02).
RESTRICTED_PORTS: frozenset[int] = frozenset(
    {
        1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79,
        87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137,
        139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532,
        540, 548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723,
        2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669,
        6679, 6697, 10080,
    }
)
# 19 of the 64511 ports from 1024 are refused: 20 in a row do not happen; the
# bound only keeps the loop finite.
ATTEMPTS = 20


def browsable(port: int) -> bool:
    """Return whether Chrome opens `port`."""
    return port not in RESTRICTED_PORTS


def browsable_socket(host: str = "127.0.0.1") -> socket.socket:
    """Return a TCP socket bound to a port of `host` the OS picked and Chrome opens; it does not listen.

    Raises `OSError` when every one of `ATTEMPTS` ports is refused, with the
    sockets closed.
    """
    for _ in range(ATTEMPTS):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((host, 0))
            if browsable(sock.getsockname()[1]):
                return sock
        except BaseException:
            sock.close()
            raise
        sock.close()
    raise OSError(f"no port that Chrome accepts after {ATTEMPTS} attempts")
