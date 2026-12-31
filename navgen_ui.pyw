import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk


class NavGenUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("L4D2 NavGen")
        self.root.geometry("560x380")
        self.root.minsize(480, 320)

        self.script_dir = os.path.dirname(os.path.abspath(__file__))
        self.script_path = os.path.join(self.script_dir, "l4d2_navgen.py")
        self.process = None

        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 6, "pady": 3}

        # --- Mapa ---
        frame_map = ttk.LabelFrame(self.root, text="Selecione o Mapa", padding=5)
        frame_map.pack(fill="x", **pad)

        self.var_map = tk.StringVar()
        ttk.Entry(frame_map, textvariable=self.var_map).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(frame_map, text="Procurar...", command=self._browse_vmf).pack(side="right")

        # --- Modo e Opções ---
        frame_opts = ttk.LabelFrame(self.root, text="Opções", padding=5)
        frame_opts.pack(fill="x", **pad)

        row_mode = ttk.Frame(frame_opts)
        row_mode.pack(fill="x")

        self.var_mode = tk.StringVar(value="normal")
        ttk.Label(row_mode, text="Modo:").pack(side="left", padx=(0, 6))
        ttk.Radiobutton(row_mode, text="Normal", variable=self.var_mode, value="normal").pack(side="left", padx=(0, 12))
        ttk.Radiobutton(row_mode, text="Rápido", variable=self.var_mode, value="fast").pack(side="left")

        row_flags = ttk.Frame(frame_opts)
        row_flags.pack(fill="x", pady=(4, 0))

        self.var_regen = tk.BooleanVar(value=False)
        self.var_dry = tk.BooleanVar(value=False)
        ttk.Checkbutton(row_flags, text="Recriar do zero", variable=self.var_regen).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(row_flags, text="Apenas analisar", variable=self.var_dry).pack(side="left")

        # --- Botões ---
        frame_btns = ttk.Frame(self.root)
        frame_btns.pack(fill="x", padx=6, pady=3)

        self.btn_run = ttk.Button(frame_btns, text="▶ Gerar", command=self._start_run)
        self.btn_run.pack(side="left", ipadx=8, ipady=2)

        self.btn_stop = ttk.Button(frame_btns, text="■ Cancelar", command=self._stop_run, state="disabled")
        self.btn_stop.pack(side="left", padx=(6, 0), ipadx=4, ipady=2)

        ttk.Button(frame_btns, text="Limpar", command=self._clear_log).pack(side="right", ipady=2)

        # --- LOG ---
        frame_log = ttk.LabelFrame(self.root, text="LOG", padding=4)
        frame_log.pack(fill="both", expand=True, **pad)

        self.log_box = scrolledtext.ScrolledText(
            frame_log,
            wrap="word",
            font=("Consolas", 9),
            bg="#1e1e1e",
            fg="#e0e0e0",
            insertbackground="#ffffff",
            state="disabled",
        )
        self.log_box.pack(fill="both", expand=True)

        self.log_box.tag_config("error", foreground="#ff6b6b")
        self.log_box.tag_config("warning", foreground="#ffd166")
        self.log_box.tag_config("check", foreground="#6bc5ff")
        self.log_box.tag_config("info", foreground="#8ce99a")

    def _browse_vmf(self):
        path = filedialog.askopenfilename(
            title="Selecione o arquivo .vmf do mapa",
            filetypes=[("Valve Map File", "*.vmf"), ("Todos os arquivos", "*.*")],
        )
        if path:
            self.var_map.set(path)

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
            messagebox.showwarning("Mapa vazio", "Escolha um arquivo .vmf ou digite o nome do mapa.")
            return None

        if not os.path.exists(self.script_path):
            messagebox.showerror(
                "Script não encontrado",
                f"Coloque este arquivo na mesma pasta do l4d2_navgen.py.\n\nProcurado em:\n{self.script_path}",
            )
            return None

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
        self._append_log("Executando: " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n\n", "info")

        self.btn_run.configure(state="disabled")
        self.btn_stop.configure(state="normal")

        thread = threading.Thread(target=self._run_process, args=(cmd,), daemon=True)
        thread.start()

    def _run_process(self, cmd):
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            self.process = subprocess.Popen(
                cmd,
                cwd=self.script_dir,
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
                self._append_log("\n✔ Concluído com sucesso!\n", "info")
            else:
                self._append_log(f"\n✖ Processo finalizado com código {rc}.\n", "error")
        except Exception as exc:
            self._append_log(f"\nERROR: falha ao executar o script: {exc}\n", "error")
        finally:
            self.process = None
            self.root.after(0, self._on_finish)

    def _stop_run(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self._append_log("\n⚠ Execução cancelada pelo usuário.\n", "warning")

    def _on_finish(self):
        self.btn_run.configure(state="normal")
        self.btn_stop.configure(state="disabled")


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except Exception:
        pass
    NavGenUI(root)
    root.mainloop()