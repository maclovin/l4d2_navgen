"""Checks that need neither the game nor Steam: the scripts load, the settings are read
and saved, a made-up map is found and analyzed, and the GUI window builds.

    python -m unittest discover tests

With NAVGEN_CLI set to the l4d2_navgen.exe made by scripts\build_exe.cmd, the command
line checks run that program instead, and the folder around it is checked too. With
NAVGEN_VERSION set, --version has to report it.
"""
import copy
import importlib.machinery
import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import l4d2_navgen as ng  # noqa: E402

BUNDLED = os.environ.get("NAVGEN_CLI")
CLI = [BUNDLED] if BUNDLED else [sys.executable, str(ROOT / "l4d2_navgen.py")]
MAP = [{"classname": "worldspawn"},
       {"classname": "info_player_start", "origin": "0 0 0"},
       {"classname": "info_director", "origin": "0 0 0"},
       {"classname": "weapon_first_aid_kit_spawn", "origin": "128 0 0"}]


def write_bsp(path, entities):
    """A .bsp with entities and an empty world, which is all the analysis reads."""
    text = "".join("{\n" + "".join(f'"{k}" "{v}"\n' for k, v in e.items()) + "}\n"
                   for e in entities)
    lumps = {ng.LUMP_ENTITIES: text.encode("latin1") + b"\0",
             # The world's head is leaf 0, which has no brushes.
             ng.LUMP_MODELS: struct.pack(ng.MODEL, *[0.0] * 9, -1, 0, 0),
             ng.LUMP_LEAVES: struct.pack(ng.LEAF, 0, 0, 0, 0)}
    start = 8 + 64 * 16 + 4  # after the lump directory and the map revision
    header = body = b""
    for i in range(64):
        data = lumps.get(i, b"")
        header += struct.pack("<4I", 0, start + len(body), len(data), 0)  # L4D2 order
        body += data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"VBSP" + struct.pack("<i", 21) + header + struct.pack("<i", 1) + body)


def run_cli(*args, cwd):
    result = subprocess.run([*CLI, *map(str, args)], cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=120,
                            env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return result.returncode, result.stdout + result.stderr


class Script(unittest.TestCase):
    def test_vscripts_load(self):
        names = [p.stem for p in (ROOT / "vscripts").glob("*.nut")]
        self.assertIn("common", names)
        ng.nut(*names)

    def test_shipped_settings_are_the_defaults(self):
        self.assertEqual(ng.read_config(ROOT / "l4d2_navgen.ini"), ng.Config())

    def test_find_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            sources, maps = Path(tmp, "sources"), Path(tmp, "maps")
            for f in (sources / "a.vmf", maps / "a.bsp", maps / "b.bsp"):
                f.parent.mkdir(exist_ok=True)
                f.write_bytes(b"")

            def find(name):
                return ng.find_map([sources], maps, name)
            self.assertEqual(find("a"), (sources / "a.vmf").resolve())
            self.assertEqual(find("b"), (maps / "b.bsp").resolve())
            self.assertEqual(find("a.bsp"), (maps / "a.bsp").resolve())
            self.assertEqual(find(str(maps / "b.bsp")), (maps / "b.bsp").resolve())
            with self.assertRaises(ng.NavError):
                find("c")

    def test_made_up_map_is_analyzed(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_bsp(Path(tmp, "m.bsp"), MAP)
            info = ng.analyze(ng.Bsp(Path(tmp, "m.bsp")))
        self.assertEqual((len(info.starts), len(info.targets), info.warnings), (1, 1, []))


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # Long names, as the script prints them: TEMP may have 8.3 ones (RUNNER~1).
        self.dir = Path(self.tmp.name).resolve()
        self.game = self.dir / "game"
        (self.game / "left4dead2" / "maps").mkdir(parents=True)
        (self.game / "left4dead2.exe").write_bytes(b"")
        write_bsp(self.game / "left4dead2" / "maps" / "made_up.bsp", MAP)
        # Empty settings: the defaults, whatever the .ini next to the program says.
        self.ini = self.dir / "empty.ini"
        self.ini.write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def dry_run(self, map_arg, game=None):
        return run_cli(map_arg, "--dry-run", "--config", self.ini,
                       "--game-dir", game or self.game, cwd=self.dir)

    def test_help(self):
        code, out = run_cli("--help", cwd=self.dir)
        self.assertEqual(code, 0, out)
        self.assertIn("--dry-run", out)

    def test_version(self):
        code, out = run_cli("--version", cwd=self.dir)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(),
                         f"l4d2_navgen {os.environ.get('NAVGEN_VERSION') or ng.version()}")

    def test_dry_run_by_name_finds_the_compiled_map(self):
        code, out = self.dry_run("made_up")
        self.assertEqual(code, 0, out)
        self.assertIn("made_up.bsp ->", out)
        self.assertIn("Found 1 start(s), 1 target(s)", out)

    def test_dry_run_of_a_vmf_older_than_its_bsp(self):
        vmf = self.game / "sdk_content" / "mapsrc" / "made_up.vmf"
        vmf.parent.mkdir(parents=True)
        vmf.write_text("")
        hour_ago = time.time() - 3600
        os.utime(vmf, (hour_ago, hour_ago))
        code, out = self.dry_run("made_up")
        self.assertEqual(code, 0, out)
        self.assertIn("made_up.vmf ->", out)
        self.assertIn("Using the compiled map", out)

    def test_dry_run_of_a_bsp_outside_the_game(self):
        bsp = self.dir / "elsewhere" / "their map.bsp"
        write_bsp(bsp, MAP)
        code, out = self.dry_run(bsp)
        self.assertEqual(code, 0, out)
        self.assertIn(str(bsp.with_suffix(".nav")), out)
        self.assertFalse(list(self.dir.rglob("*.nav")))

    def test_errors_are_reported(self):
        code, out = self.dry_run("made_up", game=self.dir / "elsewhere")
        self.assertEqual(code, 1, out)
        self.assertIn("left4dead2.exe not found", out)
        code, out = self.dry_run("nowhere")
        self.assertEqual(code, 1, out)
        self.assertIn("map not found", out)


def load_gui():
    loader = importlib.machinery.SourceFileLoader("l4d2_navgen_gui",
                                                  str(ROOT / "l4d2_navgen_gui.pyw"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name,
                                                                             loader))
    loader.exec_module(module)
    return module


class Gui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui = load_gui()

    def test_settings_are_saved_with_their_comments(self):
        gui = self.gui
        text = (ROOT / "l4d2_navgen.ini").read_text(encoding="utf-8")
        values = copy.deepcopy(gui.default_settings(ng))
        values["game"]["timeout"] = "450"
        values["maps"]["sources"] = "sdk_content/mapsrc\nmy maps"
        with tempfile.TemporaryDirectory() as tmp:
            ini = Path(tmp, "l4d2_navgen.ini")
            ini.write_text(gui.update_settings_text(text, values), encoding="utf-8")
            saved = ini.read_text(encoding="utf-8")
            self.assertEqual(gui.read_settings(ini, gui.default_settings(ng)), (values, None))
            config = ng.read_config(ini)
        comments = [line for line in text.splitlines() if line.startswith(";")]
        self.assertEqual([line for line in saved.splitlines() if line.startswith(";")], comments)
        self.assertEqual(config.timeout, 450)
        self.assertEqual(len(config.sources), 2)

    def test_window_builds(self):
        try:
            root = self.gui.tk.Tk()
        except self.gui.tk.TclError as e:
            self.skipTest(f"no display: {e}")
        try:
            self.gui.apply_theme(root)
            app = self.gui.NavGenUI(root)
            root.update()
            self.assertEqual(app.footer.cget("text"), f"{self.gui.APP_NAME} {ng.version()}")
        finally:
            root.destroy()

    def test_settings_open_once_and_on_the_screen(self):
        tk = self.gui.tk
        try:
            root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"no display: {e}")
        try:
            self.gui.apply_theme(root)
            app = self.gui.NavGenUI(root)
            root.geometry("620x440+100+3000")  # the main window below the screen
            root.update()
            left, top, right, bottom = self.gui.work_area(root)
            with mock.patch.object(ng, "CONFIG", ROOT / "tests" / "missing.ini"):
                app._open_settings()
                app._open_settings()
            root.update()
            windows = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            self.assertEqual(len(windows), 1)
            win = windows[0]
            self.assertTrue(win.winfo_viewable())
            self.assertGreaterEqual(win.winfo_y(), top)
            self.assertGreaterEqual(win.winfo_x(), left)
            self.assertLessEqual(win.winfo_rootx() + win.winfo_width(), right)
            # Whole on the screen, unless the screen is smaller than the window.
            if win.winfo_y() > top:
                self.assertLessEqual(win.winfo_rooty() + win.winfo_height(), bottom)
            with mock.patch.object(self.gui.messagebox, "askyesno",
                                   side_effect=AssertionError("asked about unsaved changes")):
                app.settings.cancel()
            self.assertFalse(win.winfo_exists())
        finally:
            root.destroy()


@unittest.skipUnless(BUNDLED, "checks the folder made by scripts\\build_exe.cmd")
class Bundle(unittest.TestCase):
    def test_files(self):
        folder = Path(BUNDLED).parent
        for name in ("L4D2 Navgen GUI.exe", "l4d2_navgen.exe", "l4d2_navgen.ini", "README.md",
                     "LICENSE", "scripts/create_shortcut.cmd", "_internal/VERSION",
                     "_internal/assets/l4d2_navgen_gui.ico"):
            self.assertTrue((folder / name).is_file(), name)
        self.assertEqual(sorted(p.name for p in (folder / "_internal/vscripts").glob("*.nut")),
                         sorted(p.name for p in (ROOT / "vscripts").glob("*.nut")))


if __name__ == "__main__":
    unittest.main()
