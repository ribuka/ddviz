# PyInstaller spec of ddviz: a onedir build, run by packaging/build.py.
# config/, the notices and the licenses are copied next to the exe by build.py.
import json
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH).parent
src = root / "src"

a = Analysis(
    [str(src / "ddviz" / "__main__.py")],
    pathex=[str(src)],
    # The package's metadata: the app menu's Version reads it. The .NET
    # Standard 2.0 support files for .NET Framework 4.6.1-4.7.0 go next to
    # pythonnet's Python.Runtime.dll, which loads them from its own folder:
    # without them, .NET Framework 4.6.2 (Windows Server 2016) cannot load it.
    # The large table's script and stylesheet, and awesome_datatable's static
    # files and templates (the reader imports it), go in their packages'
    # folders, where their STATIC_DIR (next to __init__.py) points.
    datas=[
        (str(src / "ddviz" / "static"), "ddviz/static"),
        *copy_metadata("ddviz"),
        (str(root / "packaging" / "netfx" / "*.dll"), "pythonnet/runtime"),
        *collect_data_files("awesome_datatable_large"),
        *collect_data_files("awesome_datatable"),
    ],
    # The worker imports these inside functions, after the protocol starts;
    # polars_helpers is the join's (ddviz.compute.join) and the schema's
    # (ddviz.compute.tasks.columns); awesome_datatable_large.reader is for the
    # large table's reading task.
    hiddenimports=[
        "ddviz.workers.worker",
        "ddviz.compute.tasks.run",
        "polars_helpers",
        "awesome_datatable_large",
        "awesome_datatable_large.reader",
    ],
)
# The source paths of every bundled file, for build.py to find the
# distributions they come from and copy their licenses
# (packaging/bundled_licenses.py, BUNDLED_FILES: this fixed path).
bundled = root / "build" / "bundled-files.json"
bundled.parent.mkdir(parents=True, exist_ok=True)
sources = {src for toc in (a.scripts, a.pure, a.binaries, a.datas) for _, src, _ in toc if src}
bundled.write_text(json.dumps(sorted(sources)), encoding="utf-8")
pyz = PYZ(a.pure)
# Shown by the bootloader before Python loads, until the window shows
# (ddcommon.desktop.splash). The image is a plain #f3f3f3 rectangle, 360 x 100
# px, that build.py writes at this fixed path before running PyInstaller.
# The text is in Tk's default font (Segoe UI on Windows): a family with a
# space would need Tcl braces, as PyInstaller does not quote it. Its origin is
# its lower left corner; its size is in pixels (negative), like the image's,
# so that it stays inside at any display scale.
splash = Splash(
    str(root / "build" / "splash.png"),
    binaries=a.binaries,
    datas=a.datas,
    text_pos=(24, 62),
    text_size=-20,
    text_color="#1f1f1f",
    text_default="Starting ddviz…",  # an ellipsis, U+2026
    always_on_top=False,
)
exe = EXE(
    pyz,
    a.scripts,
    splash,
    [],
    exclude_binaries=True,
    name="ddviz",
    # Made from static/icon.svg by packaging/icon.py. Windows also gives it to
    # the window: pywebview takes the exe's icon when none is passed.
    icon=str(src / "ddviz" / "static" / "ddviz.ico"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, splash.binaries, name="ddviz", upx=False)
