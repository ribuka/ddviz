"""Tests of the app's icon: the ICO that ``packaging/icon.py`` packs, and the committed one."""

from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
ICON_SCRIPT = ROOT / "packaging" / "icon.py"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _load_icon() -> ModuleType:
    """Load ``packaging/icon.py``, which is not in a package.

    Returns
    -------
    ModuleType
        The module.
    """
    spec = importlib.util.spec_from_file_location("ddviz_icon", ICON_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _read_ico(data: bytes) -> list[tuple[int, bytes]]:
    """Return each image of the ICO `data` as a pair of its size in the directory and its bytes.

    Parameters
    ----------
    data : bytes
        The ICO.

    Returns
    -------
    list[tuple[int, bytes]]
        The images, in the directory's order; a size of 0 is read as 256.
    """
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1)
    images = []
    for i in range(count):
        width, height, _, _, planes, bits, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        assert (width, planes, bits) == (height, 1, 32)
        images.append((width or 256, data[offset : offset + size]))
    return images


def test_pack_ico_holds_each_png_as_it_is() -> None:
    """Each image is stored byte for byte, with 256 written as 0 in the directory."""
    icon = _load_icon()
    images = [(16, b"sixteen"), (48, b"forty-eight"), (256, b"two hundred fifty-six")]

    data = icon.pack_ico(images)

    assert _read_ico(data) == images
    assert data[6] == 16
    assert data[6 + 16 * 2] == 0


def test_committed_ico_has_every_size_as_rgba_png() -> None:
    """``ddviz.ico`` holds an RGBA PNG of each size of ``SIZES``, at that size."""
    icon = _load_icon()

    images = _read_ico(icon.ICO.read_bytes())

    assert [size for size, _ in images] == list(icon.SIZES)
    for size, png in images:
        assert png.startswith(PNG_SIGNATURE)
        width, height, depth, color_type = struct.unpack_from(">IIBB", png, 16)
        assert (width, height, depth, color_type) == (size, size, 8, 6)


def test_page_links_the_svg_as_favicon() -> None:
    """The graph page's favicon is the icon's SVG, which is in the static folder."""
    icon = _load_icon()
    page = (icon.STATIC / "index.html").read_text(encoding="utf-8")

    assert '<link rel="icon" href="/static/icon.svg" type="image/svg+xml">' in page
    assert icon.SVG.is_file()
