# Built by scripts\build_exe.cmd. Two programs share one folder: the GUI, without a
# console, and the CLI, with one. The GUI hides the CLI's console, which the
# compilers then reuse instead of each opening a window.
import os
import sys

ROOT = os.path.dirname(SPECPATH)
sys.path.insert(0, ROOT)
from l4d2_navgen import version

# What both programs show as their version: NAVGEN_VERSION, which the release
# workflow sets to the tag, or else what git says about this checkout.
VERSION = os.path.join(ROOT, "build", "VERSION")
os.makedirs(os.path.dirname(VERSION), exist_ok=True)
with open(VERSION, "w", encoding="utf-8") as f:
    f.write(os.environ.get("NAVGEN_VERSION") or version())

GUI_ICON = os.path.join(ROOT, "assets", "l4d2_navgen_gui.ico")
CLI_ICON = os.path.join(ROOT, "assets", "l4d2_navgen_cli.ico")

gui = Analysis(
    [os.path.join(ROOT, "l4d2_navgen_gui.pyw")],
    pathex=[ROOT],
    datas=[(GUI_ICON, "assets")],
)
cli = Analysis(
    [os.path.join(ROOT, "l4d2_navgen.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "vscripts"), "vscripts"), (VERSION, ".")],
    excludes=["tkinter"],
)

gui_exe = EXE(
    PYZ(gui.pure),
    gui.scripts,
    [],
    exclude_binaries=True,
    name="L4D2 Navgen GUI",
    icon=GUI_ICON,
    console=False,
    upx=False,
)
cli_exe = EXE(
    PYZ(cli.pure),
    cli.scripts,
    # python -u -X utf8: lines reach the GUI's log at once, and accents come out right.
    [("u", None, "OPTION"), ("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="l4d2_navgen",
    icon=CLI_ICON,
    console=True,
    upx=False,
)
COLLECT(
    gui_exe, gui.binaries, gui.datas,
    cli_exe, cli.binaries, cli.datas,
    name="L4d2 Navgen",
    upx=False,
)
