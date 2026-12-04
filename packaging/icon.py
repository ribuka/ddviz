r"""Make the app's icon ``src/ddviz/static/ddviz.ico`` from ``src/ddviz/static/icon.svg``.

Run from the repository root with ``uv run packaging/icon.py`` after changing
the SVG, and commit both files. The installed Chrome (through Playwright, of
the dev group) draws the SVG at each size of ``SIZES`` with a transparent
background, and the PNGs go into the ICO as they are. ``ddviz.spec`` gives the
ICO to the exe, and ``index.html`` uses the SVG as the favicon.
"""

from __future__ import annotations

import struct
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "ddviz" / "static"
SVG = STATIC / "icon.svg"
ICO = STATIC / "ddviz.ico"

# The sizes Windows picks from: the title bar and the taskbar at 100 % to
# 200 % scaling, and Explorer's views up to its largest.
SIZES = (16, 24, 32, 48, 64, 128, 256)

_ICO_HEADER = "<HHH"  # reserved, type (1: icon), count
_ICO_ENTRY = "<BBBBHHII"  # width, height, colors, reserved, planes, bits, size, offset


def render_pngs(svg: str, sizes: tuple[int, ...]) -> list[bytes]:
    """Draw `svg` as a square PNG of each size in `sizes`, with a transparent background.

    Parameters
    ----------
    svg : str
        The SVG document, with a square ``viewBox``.
    sizes : tuple[int, ...]
        The widths (and heights) in pixels.

    Returns
    -------
    list[bytes]
        The PNGs, in the order of `sizes`.
    """
    pngs = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(device_scale_factor=1)
        for size in sizes:
            page.set_viewport_size({"width": size, "height": size})
            page.set_content(
                "<!doctype html><style>html,body{margin:0;background:transparent}"
                f"svg{{display:block;width:{size}px;height:{size}px}}</style>{svg}"
            )
            clip = {"x": 0, "y": 0, "width": size, "height": size}
            pngs.append(page.screenshot(clip=clip, omit_background=True))
        browser.close()
    return pngs


def pack_ico(images: list[tuple[int, bytes]]) -> bytes:
    """Return an ICO that holds each PNG of `images` as it is.

    Parameters
    ----------
    images : list[tuple[int, bytes]]
        Pairs of a size in pixels (1 to 256) and a square, 32-bit RGBA PNG of
        that size.

    Returns
    -------
    bytes
        The ICO.
    """
    offset = struct.calcsize(_ICO_HEADER) + struct.calcsize(_ICO_ENTRY) * len(images)
    entries = []
    for size, png in images:
        side = size % 256  # 0 stands for 256
        entries.append(struct.pack(_ICO_ENTRY, side, side, 0, 0, 1, 32, len(png), offset))
        offset += len(png)
    header = struct.pack(_ICO_HEADER, 0, 1, len(images))
    return header + b"".join(entries) + b"".join(png for _, png in images)


def main() -> None:
    """Write ``ddviz.ico`` from ``icon.svg``."""
    pngs = render_pngs(SVG.read_text(encoding="utf-8"), SIZES)
    ICO.write_bytes(pack_ico(list(zip(SIZES, pngs, strict=True))))
    print(f"wrote {ICO.relative_to(ROOT)} ({', '.join(map(str, SIZES))} px)")


if __name__ == "__main__":
    main()
