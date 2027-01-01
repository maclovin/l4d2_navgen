import configparser
import os
import re
import subprocess
import sys
import tempfile
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_NAME = "L4D2 Navgen GUI"

# True in the .exe made by scripts\build_exe.cmd.
FROZEN = getattr(sys, "frozen", False)

# Classic Steam (VGUI) colors.
BG = "#4c5844"
HOVER = "#5a6a50"
FIELD = "#3e4637"
CONSOLE = "#333b2d"
LIGHT = "#889180"
DARK = "#282e22"
TEXT = "#d8ded3"
DIM = "#a0aa95"
AMBER = "#c4b550"
SELECT = "#958831"
FONT = ("Tahoma", 9)
MONO = ("Consolas", 9)

LOG_COLORS = {"error": "#ff8a70", "warning": AMBER, "check": "#94c8e8", "info": "#acd884"}


def apply_theme(root: tk.Tk):
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")  # the only built-in theme that takes custom colors
    style.configure(".", background=BG, foreground=TEXT, font=FONT, bordercolor=DARK,
                    lightcolor=LIGHT, darkcolor=DARK, troughcolor=FIELD, focuscolor=AMBER,
                    fieldbackground=FIELD, insertcolor=TEXT, arrowcolor=TEXT,
                    selectbackground=SELECT, selectforeground=TEXT)
    style.map(".", foreground=[("disabled", DIM)])
    style.configure("TButton", padding=(10, 3), anchor="center")
    style.map("TButton",
              background=[("pressed", FIELD), ("active", HOVER), ("disabled", BG)],
              lightcolor=[("pressed", DARK)], darkcolor=[("pressed", LIGHT)])
    style.configure("TEntry", padding=3, lightcolor=FIELD)
    style.map("TEntry", lightcolor=[("focus", AMBER)])
    style.configure("TLabelframe", padding=6)
    style.configure("TLabelframe.Label", foreground=TEXT)
    style.configure("Hint.TLabel", foreground=DIM)
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, indicatorbackground=FIELD, indicatorforeground=TEXT,
                        upperbordercolor=DARK, lowerbordercolor=LIGHT)
        style.map(name, background=[("active", BG)],
                  indicatorbackground=[("pressed", BG), ("active", HOVER)])
    style.configure("Vertical.TScrollbar", background=BG, gripcount=0)
    style.map("Vertical.TScrollbar", background=[("active", HOVER)])


def text_widget(parent, **options) -> tk.Text:
    return tk.Text(parent, bg=FIELD, fg=TEXT, insertbackground=TEXT, selectbackground=SELECT,
                   selectforeground=TEXT, relief="flat", borderwidth=0, highlightthickness=1,
                   highlightbackground=DARK, highlightcolor=AMBER, padx=4, pady=3, **options)


def color_title_bar(window):
    """Title bar in the theme colors on Windows 11; ignored elsewhere."""
    if os.name != "nt":
        return
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())

        def colorref(color):
            r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
            return r | g << 8 | b << 16

        # DWMWA_USE_IMMERSIVE_DARK_MODE, _BORDER_COLOR, _CAPTION_COLOR, _TEXT_COLOR
        for attribute, value in ((20, 1), (34, colorref(DARK)), (35, colorref(BG)),
                                 (36, colorref(TEXT))):
            value = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value),
                                                       ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def work_area(window) -> tuple:
    """(left, top, right, bottom) of the monitor the window is on, without the taskbar."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class MonitorInfo(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            user32 = ctypes.WinDLL("user32")
            user32.GetParent.restype = wintypes.HWND
            user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
            user32.MonitorFromWindow.restype = wintypes.HMONITOR
            user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
            monitor = user32.MonitorFromWindow(user32.GetParent(window.winfo_id()), 2)  # nearest
            info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
            if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                area = info.rcWork
                return area.left, area.top, area.right, area.bottom
        except (AttributeError, OSError):
            pass
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


def show_error(kind, error, tb):
    """Tk callback errors; pythonw and the .exe have no console to print them."""
    lines = traceback.format_exception(kind, error, tb)
    if sys.stderr:
        sys.stderr.write("".join(lines))
    messagebox.showerror(APP_NAME, "Something went wrong:\n\n" + "".join(lines[-6:]).strip())


def app_version() -> str:
    """The version l4d2_navgen reports; empty when it is not next to this file."""
    try:
        import l4d2_navgen
    except ImportError:
        return ""
    return l4d2_navgen.version()


# Fields of the settings window: key, label, kind (text, folder, folders, program), hint.
SETTINGS = {
    "game": ("Game", [
        ("folder", "Game folder", "folder",
         "Empty: found through Steam. A relative path starts at the folder of the settings file."),
        ("launch_options", "Launch options", "text", "Extra options to open the game."),
        ("timeout", "Timeout", "text", "Seconds without progress before giving up."),
    ], None),
    "maps": ("Maps", [
        ("sources", "Map sources", "folders",
         "Where a map given by name is looked for, one folder per line."),
        ("compiled", "Compiled maps", "folder",
         "Where the .bsp is looked for and the .nav is written."),
    ], None),
    "compile": ("Compilers", [
        ("vbsp", "vbsp", "program", None),
        ("vbsp_options", "vbsp options", "text", None),
        ("vvis", "vvis", "program", None),
        ("vvis_options", "vvis options", "text", None),
        ("vrad", "vrad", "program", None),
        ("vrad_options", "vrad options", "text", None),
    ], "Used when the .bsp is missing or older than the .vmf. An empty vvis or vrad skips that step."),
}

SECTION_LINE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
KEY_LINE = re.compile(r"^([A-Za-z0-9_]+)\s*[=:]\s*(.*)$")


def join_options(options) -> str:
    return " ".join(f'"{o}"' if not o or " " in o else o for o in options)


def default_settings(ng) -> dict:
    """The script's defaults, as written in the .ini."""
    config = ng.Config()
    timeout = float(config.timeout)
    values = {
        "game": {"folder": str(config.game or ""),
                 "launch_options": join_options(config.launch),
                 "timeout": str(int(timeout)) if timeout.is_integer() else str(timeout)},
        "maps": {"sources": "\n".join(p.as_posix() for p in config.sources),
                 "compiled": config.maps.as_posix()},
        "compile": {},
    }
    for tool in config.tools:
        values["compile"][tool.name] = tool.path.as_posix() if tool.path else ""
        values["compile"][f"{tool.name}_options"] = join_options(tool.options)
    return values


def read_settings(path: Path, defaults: dict):
    """Values of the .ini (defaults for missing keys), and the error if it cannot be read."""
    values = {section: dict(keys) for section, keys in defaults.items()}
    if not path.is_file():
        return values, None
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
    try:
        with open(path, encoding="utf-8-sig") as f:
            parser.read_file(f)
    except (OSError, UnicodeError, configparser.Error) as e:
        return values, str(e)
    for section, keys in values.items():
        for key in keys:
            text = parser.get(section, key, fallback=None)
            if text is not None:
                keys[key] = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return values, None


def ini_entry(key: str, value: str, comment: str = "") -> list:
    first, *more = value.split("\n")
    return [(f"{key} = {first}" if first else f"{key} =") + comment] + [f"    {m}" for m in more]


def update_settings_text(text: str, values: dict) -> str:
    """Replaces the values in place, keeping comments, blank lines and order."""
    lines = text.split("\n")
    pending = {section: dict(keys) for section, keys in values.items()}
    out = []

    def add_missing(section):
        keys = pending.get(section)
        if keys:
            end = len(out)
            while end and not out[end - 1].strip():
                end -= 1
            out[end:end] = [line for key, value in keys.items() for line in ini_entry(key, value)]
            keys.clear()

    section = None
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        match = SECTION_LINE.match(line)
        if match:
            add_missing(section)
            section = match.group(1).strip()
            out.append(line)
            continue
        match = KEY_LINE.match(line)
        key = match.group(1).lower() if match else None
        if key and key in pending.get(section, {}):
            inline = re.search(r"\s+[;#]", match.group(2))
            out += ini_entry(key, pending[section].pop(key), match.group(2)[inline.start():] if inline else "")
            # Drop the old continuation lines.
            while i < len(lines) and lines[i][:1] in (" ", "\t") and lines[i].strip() \
                    and lines[i].strip()[0] not in "#;":
                i += 1
            continue
        out.append(line)
    add_missing(section)
    missing = [(section, keys) for section, keys in pending.items() if keys]
    if missing:
        while out and not out[-1].strip():
            out.pop()
        for section, keys in missing:
            out += ["", f"[{section}]"] + [l for k, v in keys.items() for l in ini_entry(k, v)]
        out.append("")
    return "\n".join(out)


def new_settings_text(values: dict) -> str:
    out = []
    for section, keys in values.items():
        out += [f"[{section}]"] + [l for k, v in keys.items() for l in ini_entry(k, v)] + [""]
    return "\n".join(out)


class SettingsWindow:
    """Edits l4d2_navgen.ini; Save writes only what the script accepts."""

    def __init__(self, parent: tk.Tk, ng):
        self.ng = ng
        self.path = Path(ng.CONFIG)
        self.defaults = default_settings(ng)
        self.loaded, error = read_settings(self.path, self.defaults)
        self.broken = error is not None
        self.fields = {}

        self.win = tk.Toplevel(parent)
        self.win.title(f"Settings - {APP_NAME}")
        self.win.configure(bg=BG)
        self.win.transient(parent)
        self.win.resizable(True, False)
        self.win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.win.bind("<Escape>", lambda _: self.cancel())
        self._build()
        self._show(self.loaded)

        self.win.update_idletasks()
        width, height = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        left, top, right, bottom = work_area(parent)
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 3
        # On the monitor of the main window, borders and title bar included.
        x = max(left, min(x, right - width - 16))
        y = max(top, min(y, bottom - height - 40))
        self.win.geometry(f"+{x}+{y}")
        self.win.minsize(width, height)
        color_title_bar(self.win)
        self.show()
        if error:
            messagebox.showwarning(
                "Settings", f"{self.path} could not be read, so the fields show the defaults. "
                            f"Saving replaces the file.\n\n{error}", parent=self.win)

    def show(self):
        """Brings the window to the front; the main window waits until it closes."""
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()
        try:
            self.win.grab_set()
        except tk.TclError:  # not on screen yet
            self.win.after(100, self.win.grab_set)

    def _build(self):
        body = ttk.Frame(self.win, padding=8)
        body.pack(fill="both", expand=True)
        for section, (title, rows, note) in SETTINGS.items():
            box = ttk.LabelFrame(body, text=title)
            box.pack(fill="x", pady=(0, 6))
            box.columnconfigure(1, weight=1)
            row = 0
            for key, label, kind, hint in rows:
                many = kind == "folders"
                ttk.Label(box, text=label, width=15).grid(row=row, column=0, sticky="nw" if many else "w",
                                                          padx=(0, 10), pady=2)
                if many:
                    widget = text_widget(box, height=3, width=50, wrap="none", font=FONT, undo=True)
                    widget.bind("<Tab>", lambda e: (e.widget.tk_focusNext().focus(), "break")[1])
                else:
                    widget = ttk.Entry(box, width=50)
                widget.grid(row=row, column=1, sticky="ew", pady=2)
                if kind != "text":
                    ttk.Button(box, text="Add..." if many else "Browse...",
                               command=lambda s=section, k=key, t=kind: self._browse(s, k, t)
                               ).grid(row=row, column=2, sticky="n" if many else "", padx=(6, 0), pady=2)
                self.fields[(section, key)] = widget
                row += 1
                if hint:
                    ttk.Label(box, text=hint, style="Hint.TLabel").grid(
                        row=row, column=1, columnspan=2, sticky="w", pady=(0, 4))
                    row += 1
            if note:
                ttk.Label(box, text=note, style="Hint.TLabel").grid(
                    row=row, column=0, columnspan=3, sticky="w", pady=(4, 0))

        ttk.Label(body, style="Hint.TLabel",
                  text=f"Other relative paths start at the game folder.\nFile: {self.path}"
                  ).pack(anchor="w")
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Reset", command=self.reset).pack(side="left")
        ttk.Button(buttons, text="Save", command=self.save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.cancel).pack(side="right", padx=(0, 6))

    def _get(self, widget) -> str:
        if isinstance(widget, tk.Text):
            return "\n".join(l.strip() for l in widget.get("1.0", "end").splitlines() if l.strip())
        return widget.get().strip()

    def _put(self, widget, value: str):
        if isinstance(widget, tk.Text):
            widget.delete("1.0", "end")
            widget.insert("1.0", value)
        else:
            widget.delete(0, "end")
            widget.insert(0, value)

    def _show(self, values: dict):
        for (section, key), widget in self.fields.items():
            self._put(widget, values[section][key])

    def values(self) -> dict:
        return {section: {key: self._get(self.fields[(section, key)]) for key, *_ in rows}
                for section, (_, rows, _) in SETTINGS.items()}

    def _browse(self, section: str, key: str, kind: str):
        widget = self.fields[(section, key)]
        current = self._get(widget) if kind != "folders" else ""
        start = current if os.path.isabs(current) else None
        if kind == "program":
            path = filedialog.askopenfilename(
                parent=self.win, title=f"Select {key}.exe",
                initialdir=os.path.dirname(start) if start else None,
                filetypes=[("Programs", "*.exe"), ("All files", "*.*")])
        else:
            path = filedialog.askdirectory(parent=self.win, initialdir=start, mustexist=True)
        if not path:
            return
        path = os.path.normpath(path)
        if kind == "folders":
            current = self._get(widget)
            path = f"{current}\n{path}" if current else path
        self._put(widget, path)

    def reset(self):
        self._show(self.defaults)

    def cancel(self):
        if self.values() != self.loaded and not messagebox.askyesno(
                "Settings", "Close without saving the changes?", parent=self.win):
            return
        self._close()

    def _close(self):
        self.win.grab_release()
        self.win.destroy()

    def save(self):
        values = self.values()
        folder = values["game"]["folder"]
        if folder:
            game = (self.path.parent / self.ng.config_path(folder)).resolve()
            if not (game / "left4dead2.exe").is_file() and not messagebox.askyesno(
                    "Settings", f"left4dead2.exe is not in\n{game}\n\nSave anyway?", parent=self.win):
                return
        tmp = None
        try:
            if self.path.is_file() and not self.broken:
                raw = self.path.read_bytes()
                newline = "\r\n" if b"\r\n" in raw else "\n"
                text = update_settings_text(raw.decode("utf-8-sig").replace("\r\n", "\n"), values)
            else:
                newline, text = "\r\n", new_settings_text(values)
            # Checked by the script as a temporary file before it replaces the real one.
            fd, tmp = tempfile.mkstemp(prefix="navgen_tmp_", suffix=".ini", dir=self.path.parent)
            with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as f:
                f.write(text)
            try:
                self.ng.read_config(Path(tmp))
            except self.ng.NavError as e:
                messagebox.showerror("Settings", str(e).replace(str(Path(tmp)), self.path.name),
                                     parent=self.win)
                return
            os.replace(tmp, self.path)
            tmp = None
        except OSError as e:
            messagebox.showerror("Settings", f"Could not save {self.path}:\n{e}", parent=self.win)
            return
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        self._close()


class NavGenUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("620x440")
        self.root.minsize(520, 360)

        # In the .exe, script_dir is _internal and app_dir the folder of the .exe.
        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        self.app_dir = os.path.dirname(sys.executable) if FROZEN else self.script_dir
        if FROZEN:
            self.script_path = os.path.join(self.app_dir, "l4d2_navgen.exe")
        else:
            self.script_path = os.path.join(self.script_dir, "l4d2_navgen.py")
        self.process = None
        self.settings = None

        try:
            self.root.iconbitmap(default=os.path.join(self.script_dir, "assets", "l4d2_navgen_gui.ico"))
        except tk.TclError:
            pass

        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        frame_map = ttk.LabelFrame(self.root, text="Map")
        frame_map.pack(fill="x", **pad)
        self.var_map = tk.StringVar()
        ttk.Entry(frame_map, textvariable=self.var_map).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(frame_map, text="Browse...", command=self._browse_map).pack(side="right")
        ttk.Label(self.root, style="Hint.TLabel",
                  text="A .vmf or .bsp file, or the name of a map in the map folders (see Settings)."
                  ).pack(anchor="w", padx=12)

        frame_opts = ttk.LabelFrame(self.root, text="Options")
        frame_opts.pack(fill="x", **pad)
        row_mode = ttk.Frame(frame_opts)
        row_mode.pack(fill="x")
        self.var_mode = tk.StringVar(value="normal")
        ttk.Label(row_mode, text="Mode:").pack(side="left", padx=(0, 8))
        ttk.Radiobutton(row_mode, text="Normal", variable=self.var_mode, value="normal").pack(side="left", padx=(0, 12))
        ttk.Radiobutton(row_mode, text="Fast (skips the final analysis)", variable=self.var_mode,
                        value="fast").pack(side="left")
        row_flags = ttk.Frame(frame_opts)
        row_flags.pack(fill="x", pady=(6, 0))
        self.var_regen = tk.BooleanVar(value=False)
        self.var_dry = tk.BooleanVar(value=False)
        ttk.Checkbutton(row_flags, text="Regenerate from scratch", variable=self.var_regen).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(row_flags, text="Analyze only (dry run)", variable=self.var_dry).pack(side="left")

        frame_btns = ttk.Frame(self.root)
        frame_btns.pack(fill="x", **pad)
        self.btn_run = ttk.Button(frame_btns, text="Generate", command=self._start_run)
        self.btn_run.pack(side="left", ipadx=8)
        self.btn_stop = ttk.Button(frame_btns, text="Stop", command=self._stop_run, state="disabled")
        self.btn_stop.pack(side="left", padx=(6, 0))
        ttk.Button(frame_btns, text="Clear log", command=self._clear_log).pack(side="right")
        ttk.Button(frame_btns, text="Settings...", command=self._open_settings).pack(side="right", padx=(0, 6))

        # Packed before the log, so a smaller window shrinks the log instead.
        self.footer = ttk.Label(self.root, style="Hint.TLabel", text=f"{APP_NAME} {app_version()}".strip())
        self.footer.pack(side="bottom", anchor="e", padx=12, pady=(0, 6))

        frame_log = ttk.LabelFrame(self.root, text="Log")
        frame_log.pack(fill="both", expand=True, **pad)
        self.log_box = text_widget(frame_log, wrap="word", font=MONO, state="disabled")
        self.log_box.configure(bg=CONSOLE)
        scroll = ttk.Scrollbar(frame_log, orient="vertical", command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_box.pack(side="left", fill="both", expand=True)
        for tag, color in LOG_COLORS.items():
            self.log_box.tag_config(tag, foreground=color)

    def _open_settings(self):
        if self.settings and self.settings.win.winfo_exists():
            self.settings.show()
            return
        try:
            import l4d2_navgen
        except ImportError:
            messagebox.showerror("Script not found",
                                 f"Keep this program in the same folder as l4d2_navgen.py.\n\n"
                                 f"Looked in:\n{self.script_dir}")
            return
        self.settings = SettingsWindow(self.root, l4d2_navgen)

    def _browse_map(self):
        path = filedialog.askopenfilename(
            title="Select the map (.vmf or .bsp)",
            filetypes=[("Maps", ("*.vmf", "*.bsp")), ("All files", "*.*")],
        )
        if path:
            self.var_map.set(os.path.normpath(path))

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _append_log(self, text: str, tag: str = None):
        def _insert():
            self.log_box.configure(state="normal")
            if tag is None:
                upper = text.upper()
                if "ERROR:" in upper:
                    applied_tag = "error"
                elif "WARNING:" in upper:
                    applied_tag = "warning"
                elif "CHECK:" in upper:
                    applied_tag = "check"
                else:
                    applied_tag = None
            else:
                applied_tag = tag

            if applied_tag:
                self.log_box.insert("end", text, applied_tag)
            else:
                self.log_box.insert("end", text)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.root.after(0, _insert)

    def _find_python(self) -> str:
        exe = sys.executable
        if exe.lower().endswith("pythonw.exe"):
            candidate = exe[:-11] + "python.exe"
            if os.path.exists(candidate):
                return candidate
        return exe

    def _build_command(self):
        map_arg = self.var_map.get().strip()
        if not map_arg:
            messagebox.showwarning("No map", "Choose a .vmf or .bsp file, or type the name of a map.")
            return None

        if not os.path.exists(self.script_path):
            name = os.path.basename(self.script_path)
            messagebox.showerror(
                "Script not found",
                f"Keep this program in the same folder as {name}.\n\nLooked for:\n{self.script_path}",
            )
            return None

        if FROZEN:
            cmd = [self.script_path, map_arg]
        else:
            cmd = [self._find_python(), "-u", self.script_path, map_arg]

        if self.var_mode.get() == "fast":
            cmd.append("--fast")
        if self.var_regen.get():
            cmd.append("--regenerate")
        if self.var_dry.get():
            cmd.append("--dry-run")

        return cmd

    def _start_run(self):
        cmd = self._build_command()
        if not cmd:
            return

        self._clear_log()
        self._append_log("Running: " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n\n", "info")

        self.btn_run.configure(state="disabled")
        self.btn_stop.configure(state="normal")

        thread = threading.Thread(target=self._run_process, args=(cmd,), daemon=True)
        thread.start()

    def _run_process(self, cmd):
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            # The log is read as UTF-8 (the .exe is built in UTF-8 mode too).
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            self.process = subprocess.Popen(
                cmd,
                cwd=self.app_dir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )

            for line in self.process.stdout:
                self._append_log(line)

            rc = self.process.wait()
            if rc == 0:
                self._append_log("\nDone.\n", "info")
            else:
                self._append_log(f"\nFinished with exit code {rc}.\n", "error")
        except Exception as exc:
            self._append_log(f"\nERROR: could not run the script: {exc}\n", "error")
        finally:
            self.process = None
            self.root.after(0, self._on_finish)

    def _stop_run(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self._append_log("\nStopped by the user.\n", "warning")

    def _on_finish(self):
        self.btn_run.configure(state="normal")
        self.btn_stop.configure(state="disabled")


if __name__ == "__main__":
    root = tk.Tk()
    root.report_callback_exception = show_error
    apply_theme(root)
    NavGenUI(root)
    color_title_bar(root)
    root.mainloop()
