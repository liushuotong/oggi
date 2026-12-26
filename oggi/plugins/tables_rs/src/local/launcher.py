"""Standalone OGGI form. Form data is never interpolated into source."""

import json
import os
import re
import subprocess
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


def arguments(fields, values):
    args = []
    for f, value in zip(fields, values, strict=True):
        key, kind = f["flag"], f["type"]
        if kind == "switch":
            if value == "true":
                args.append(key)
            continue
        if not value:
            if f["required"]:
                raise ValueError(f["label"] + " 不能为空")
            continue
        if kind == "integer" and (
            not re.fullmatch(r"[+-]?[0-9]+", value)
            or not -(2**63) <= int(value) < 2**63
        ):
            raise ValueError(f["label"] + " 需要整数")
        if kind == "choice" and value not in f["options"]:
            raise ValueError(f["label"] + " 选项无效")
        if key:
            args.append(key)
        args.append(value)
    return args


class Form:
    def __init__(self, root, spec):
        self.root = root
        self.fields = spec["fields"]
        self.program = tk.StringVar()
        self.folder = tk.StringVar(value=str(Path(__file__).resolve().parent))
        self.values = []
        root.title("OGGI · " + spec["program"])
        root.geometry("800x620")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=3)
        root.rowconfigure(3, weight=2)
        ttk.Label(root, text="选择可信程序 · " + spec["program"], padding=10).grid(
            sticky="w"
        )
        canvas = tk.Canvas(root, highlightthickness=0)
        canvas.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(root, command=canvas.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        canvas.configure(yscrollcommand=scroll.set)
        frame = ttk.Frame(canvas, padding=10)
        slot = canvas.create_window(0, 0, anchor="nw", window=frame)
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(slot, width=e.width))
        frame.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        frame.columnconfigure(1, weight=1)
        self.row(frame, 0, "本机程序", self.program, "file", [])
        self.row(frame, 1, "工作目录", self.folder, "folder", [])
        for i, f in enumerate(self.fields, 2):
            var = tk.StringVar(value=f["default"])
            self.values.append(var)
            self.row(
                frame,
                i,
                f["label"] + (" *" if f["required"] else ""),
                var,
                f["type"],
                f["options"],
            )
        bar = ttk.Frame(root, padding=8)
        bar.grid(row=2, column=0, sticky="ew")
        self.button = ttk.Button(bar, text="核对并运行", command=self.run)
        self.button.pack(side="left")
        ttk.Button(bar, text="停止", command=self.stop).pack(side="left")
        self.status = tk.StringVar(value="尚未运行")
        ttk.Label(bar, textvariable=self.status).pack(side="right")
        self.output = tk.Text(root, height=10, wrap="word", state="disabled")
        self.output.grid(row=3, column=0, sticky="nsew")
        self.process = None

    def row(self, frame, i, label, var, kind, choices):
        ttk.Label(frame, text=label, wraplength=220).grid(
            row=i, column=0, sticky="w", pady=5
        )
        if kind == "switch":
            widget = ttk.Checkbutton(
                frame, variable=var, onvalue="true", offvalue="false"
            )
        elif kind == "choice":
            widget = ttk.Combobox(
                frame, textvariable=var, values=["", *choices], state="readonly"
            )
        else:
            widget = ttk.Entry(frame, textvariable=var)
        widget.grid(row=i, column=1, sticky="ew", padx=6)
        picker = {
            "file": filedialog.askopenfilename,
            "save": filedialog.asksaveasfilename,
            "folder": filedialog.askdirectory,
        }.get(kind)
        if picker:
            ttk.Button(
                frame, text="浏览", command=lambda: var.set(picker() or var.get())
            ).grid(row=i, column=2)

    def show(self, text):
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("end", text)
        self.output.configure(state="disabled")

    def run(self):
        if self.process:
            return
        try:
            exe, cwd = Path(self.program.get()), Path(self.folder.get())
            if (
                not exe.is_absolute()
                or not exe.is_file()
                or not os.access(exe, os.X_OK)
            ):
                raise ValueError("请选择可执行程序的绝对路径")
            if not cwd.is_absolute() or not cwd.is_dir():
                raise ValueError("请选择工作目录")
            argv = [str(exe), *arguments(self.fields, [v.get() for v in self.values])]
            preview = json.dumps(argv, ensure_ascii=False, indent=2)
            self.show(preview)
            if not messagebox.askokcancel(
                "确认运行本机程序",
                f"工作目录 {cwd}\n参数数组 {preview}\n请核对程序、参数和文件写入权限。",
            ):
                return
            # Keep the file open across Tk callbacks until poll() observes exit.
            self.log = tempfile.TemporaryFile()  # noqa: SIM115
            try:
                self.process = subprocess.Popen(
                    argv,
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    stdout=self.log,
                    stderr=subprocess.STDOUT,
                    shell=False,
                )
            except OSError:
                self.log.close()
                raise
            self.button.configure(state="disabled")
            self.status.set("运行中")
            self.poll()
        except (OSError, ValueError) as error:
            messagebox.showerror("无法运行", str(error))

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()

    def poll(self):
        code = self.process.poll()
        if code is None:
            self.root.after(100, self.poll)
            return
        self.log.seek(0)
        data = self.log.read(1000001)
        self.log.close()
        self.show(
            data[:1000000].decode("utf-8", "replace")
            + ("\n[已截断]" if len(data) > 1000000 else "")
        )
        self.status.set(f"退出码 {code}")
        self.process = None
        self.button.configure(state="normal")


if __name__ == "__main__":
    window = tk.Tk()
    form = Form(
        window,
        json.loads(Path(__file__).with_name("form.json").read_text(encoding="utf-8")),
    )
    window.mainloop()
