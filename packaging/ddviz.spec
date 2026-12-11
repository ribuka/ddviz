# PyInstaller spec of ddviz and the Viewer (ddviewer): one onedir build, run by
# packaging/build.py. Both exes go next to each other in dist\ddviz and share
# its _internal (one COLLECT): Python, the extension modules and the libraries'
# DLLs and data are there once. Each exe has its own Python modules (its PYZ).
# config/, the notices and the licenses are copied next to the exes by build.py.
import json
import runpy
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
src = root / "src"
# The modules left out of both exes (packaging/excluded_packages.py, which
# smoke.py checks the built folder with). One list for both: the shared
# _internal would still get a module that one Analysis leaves out and the
# other bundles. Read by path: putting packaging/ on sys.path would let its
# scripts shadow the modules that the Analyses look for.
EXCLUDES = runpy.run_path(str(root / "packaging" / "excluded_packages.py"))["EXCLUDES"]
# What the windows and the large tables of both exes need in _internal. The
# .NET Standard 2.0 support files for .NET Framework 4.6.1-4.7.0 go next to
# pythonnet's Python.Runtime.dll, which loads them from its own folder: without
# them, .NET Framework 4.6.2 (Windows Server 2016) cannot load it. The large
# table's script and stylesheet, and awesome_datatable's static files and
# templates (the reader imports it), go in their packages' folders, where their
# STATIC_DIR (next to __init__.py) points. The title bar's row and its menus,
# which both apps' pages share, go in ddcommon's.
SHARED_DATAS = [
    (str(root / "packaging" / "netfx" / "*.dll"), "pythonnet/runtime"),
    (str(src / "ddcommon" / "static"), "ddcommon/static"),
    *collect_data_files("awesome_datatable_large"),
    *collect_data_files("awesome_datatable"),
]

a = Analysis(
    [str(src / "ddviz" / "__main__.py")],
    pathex=[str(src)],
    excludes=EXCLUDES,
    # The package's metadata: the app menu's Version reads it.
    datas=[
        (str(src / "ddviz" / "static"), "ddviz/static"),
        *copy_metadata("ddviz"),
        *SHARED_DATAS,
    ],
    # The worker imports these inside functions, after the protocol starts;
    # polars_helpers is the join's (ddviz.compute.join) and the schema's
    # (ddviz.compute.tasks.columns), and its top level imports its submodules
    # lazily, out of PyInstaller's sight, so all of them are listed;
    # awesome_datatable_large.reader is for the large table's reading task.
    hiddenimports=[
        "ddviz.workers.worker",
        "ddviz.compute.tasks.run",
        *collect_submodules("polars_helpers"),
        "awesome_datatable_large",
        "awesome_datatable_large.reader",
    ],
)
# The Viewer: its own entry point, its page's static files, and the modules
# that its child process imports inside functions.
viewer = Analysis(
    [str(src / "ddviewer" / "__main__.py")],
    pathex=[str(src)],
    excludes=EXCLUDES,
    datas=[(str(src / "ddviewer" / "static"), "ddviewer/static"), *SHARED_DATAS],
    hiddenimports=[
        "ddviewer.workers.worker",
        "ddviewer.compute.tasks",
        "ddviewer.compute.duplicates",
        "ddviewer.compute.join",
        *collect_submodules("polars_helpers"),
        "awesome_datatable_large.reader",
    ],
)
# The source paths of every bundled file of both exes, for build.py to find the
# distributions they come from and copy their licenses
# (packaging/bundled_licenses.py, BUNDLED_FILES: this fixed path).
bundled = root / "build" / "bundled-files.json"
bundled.parent.mkdir(parents=True, exist_ok=True)
sources = {
    src
    for analysis in (a, viewer)
    for toc in (analysis.scripts, analysis.pure, analysis.binaries, analysis.datas)
    for _, src, _ in toc
    if src
}
bundled.write_text(json.dumps(sorted(sources)), encoding="utf-8")
# Made from static/icon.svg by packaging/icon.py. Windows also gives it to
# the window: pywebview takes the exe's icon when none is passed. The Viewer
# has the same icon: it has none of its own yet.
ICON = str(src / "ddviz" / "static" / "ddviz.ico")


def splash_of(analysis, text):
    """Return the splash screen of an exe, with ``text`` on it.

    Shown by the bootloader before Python loads, until the window shows
    (ddcommon.desktop.splash). The image is a plain #f3f3f3 rectangle, 360 x
    100 px, that build.py writes at this fixed path before running
    PyInstaller. The text is in Tk's default font (Segoe UI on Windows): a
    family with a space would need Tcl braces, as PyInstaller does not quote
    it. Its origin is its lower left corner; its size is in pixels
    (negative), like the image's, so that it stays inside at any display
    scale.
    """
    return Splash(
        str(root / "build" / "splash.png"),
        binaries=analysis.binaries,
        datas=analysis.datas,
        text_pos=(24, 62),
        text_size=-20,
        text_color="#1f1f1f",
        text_default=text,
        always_on_top=False,
    )


def exe_of(analysis, splash, name):
    """Return the exe ``name`` of an Analysis, its files left to the COLLECT."""
    return EXE(
        PYZ(analysis.pure),
        analysis.scripts,
        splash,
        [],
        exclude_binaries=True,
        name=name,
        icon=ICON,
        console=False,
        upx=False,
    )


splash = splash_of(a, "Starting ddviz…")  # an ellipsis, U+2026
viewer_splash = splash_of(viewer, "Starting ddviewer…")
coll = COLLECT(
    exe_of(a, splash, "ddviz"),
    exe_of(viewer, viewer_splash, "ddviewer"),
    a.binaries,
    a.datas,
    splash.binaries,
    viewer.binaries,
    viewer.datas,
    viewer_splash.binaries,
    name="ddviz",
    upx=False,
)
