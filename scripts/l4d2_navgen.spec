# Built by scripts\build_exe.cmd. Two programs share one folder: the window, without a
# console, and the script, with one. The window hides the script's console, which the
# compilers then reuse instead of each opening a window.
import os

ROOT = os.path.dirname(SPECPATH)
ICON = os.path.join(ROOT, "assets", "l4d2_navgen.ico")
CLI_ICON = os.path.join(ROOT, "assets", "l4d2_navgen_cli.ico")

ui = Analysis(
    [os.path.join(ROOT, "navgen_ui.pyw")],
    pathex=[ROOT],
    datas=[(ICON, "assets")],
)
cli = Analysis(
    [os.path.join(ROOT, "l4d2_navgen.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "vscripts"), "vscripts")],
    excludes=["tkinter"],
)

ui_exe = EXE(
    PYZ(ui.pure),
    ui.scripts,
    [],
    exclude_binaries=True,
    name="L4d2 Navgen",
    icon=ICON,
    console=False,
    upx=False,
)
cli_exe = EXE(
    PYZ(cli.pure),
    cli.scripts,
    # python -u -X utf8: lines reach the window's log at once, and accents come out right.
    [("u", None, "OPTION"), ("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="l4d2_navgen",
    icon=CLI_ICON,
    console=True,
    upx=False,
)
COLLECT(
    ui_exe, ui.binaries, ui.datas,
    cli_exe, cli.binaries, cli.datas,
    name="L4d2 Navgen",
    upx=False,
)
