"""Tests of the notices shipped next to the exe, read byte for byte."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"

# SHA-256 of LICENSE.txt in the nupkg of Microsoft.Web.WebView2 1.0.3856.49
# (LF line breaks, as it is there).
_SDK_LICENSE_SHA256 = "0af8f1b807512aae39c2ac1aa4d0cae65cabecb6fd554b8439a5162a0d6eca55"
# SHA-256 of LICENSE.TXT and THIRD-PARTY-NOTICES.TXT in the nupkg of
# NETStandard.Library.NETFramework 2.0.0-preview2-25405-01 (CRLF line breaks,
# as they are there).
_NETSTANDARD_SHA256 = {
    "LICENSE-NETStandard.txt": "d7a68596ab69b06f51ca278a6545148e4269a9381c26d597c13df5d88e08cf5b",
    "THIRD-PARTY-NOTICES-NETStandard.txt": (
        "0ef4dce1f4e8965f19a3b8b2f984f337d5c35e5aaf7f8a36b95aec66c301963a"
    ),
}


@pytest.mark.parametrize(
    "name",
    [
        "LICENSE-WebView2-SDK.txt",
        "LICENSE-NETStandard.txt",
        "THIRD-PARTY-NOTICES-NETStandard.txt",
        "NOTICE.txt",
    ],
)
def test_the_notices_break_lines_with_crlf(name: str) -> None:
    """Every line break is CRLF, for Notepad on Server 2016."""
    data = (PACKAGING / name).read_bytes()
    assert data
    assert data.count(b"\n") == data.count(b"\r\n")
    assert data.count(b"\r") == data.count(b"\r\n")


def test_the_notice_is_ascii() -> None:
    """NOTICE.txt has ASCII characters only."""
    (PACKAGING / "NOTICE.txt").read_bytes().decode("ascii")


def test_the_sdk_license_is_the_one_in_the_nupkg() -> None:
    """LICENSE-WebView2-SDK.txt differs from the nupkg's only in its line breaks."""
    data = (PACKAGING / "LICENSE-WebView2-SDK.txt").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == _SDK_LICENSE_SHA256


@pytest.mark.parametrize("name", sorted(_NETSTANDARD_SHA256))
def test_the_netstandard_notices_are_the_ones_in_the_nupkg(name: str) -> None:
    """The notices of the .NET Standard support files are byte for byte the nupkg's."""
    data = (PACKAGING / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == _NETSTANDARD_SHA256[name]
