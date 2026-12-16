"""Small standard-library desktop UI; backend work never runs on the Tk thread."""

import ctypes
import hashlib
import json
import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from smartstudent.config import Settings
from smartstudent.desktop_runtime import DesktopRuntime, hidden_options

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Умный студент — запуск на ПК"


class LauncherWindow:
    def __init__(self, root: tk.Tk, manager: DesktopRuntime):
        self.root, self.manager = root, manager
        self.messages: queue.Queue[tuple[str, str]] = queue.Queue()
        self.manager.report = lambda name, message: self.messages.put((name, message))
        self.busy = False
        self.stopping = False
        self.failed_api_pid = None
        self.root.title(TITLE)
        self.root.geometry("740x650")
        self.root.minsize(680, 630)
        self.root.configure(bg="#101b22")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#101b22")
        style.configure("TLabel", background="#101b22", foreground="#e9f2f0", font=("Segoe UI", 11))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"), foreground="#82d4bd")
        style.configure("Hint.TLabel", foreground="#a4b9bc", font=("Segoe UI", 10))
        style.configure(
            "TButton",
            font=("Segoe UI", 11),
            padding=(12, 8),
            background="#254f47",
            foreground="#e9f2f0",
        )
        style.map(
            "TButton",
            background=[("active", "#346b5f"), ("disabled", "#203139")],
            foreground=[("disabled", "#829397")],
        )
        style.configure("Primary.TButton", background="#82d4bd", foreground="#12332b")
        style.map(
            "Primary.TButton",
            background=[("active", "#9ce4d0"), ("disabled", "#203139")],
            foreground=[("disabled", "#829397")],
        )
        style.configure("TEntry", fieldbackground="#20363e", foreground="#e9f2f0")
        style.map("TEntry", fieldbackground=[("readonly", "#20363e")])
        style.configure("Horizontal.TProgressbar", background="#82d4bd", troughcolor="#20363e")
        style.configure(
            "TRadiobutton", background="#101b22", foreground="#e9f2f0", font=("Segoe UI", 10)
        )
        style.map("TRadiobutton", background=[("active", "#20363e")])
        style.configure(
            "TCheckbutton", background="#101b22", foreground="#e9f2f0", font=("Segoe UI", 10)
        )
        style.map("TCheckbutton", background=[("active", "#20363e")])
        frame = ttk.Frame(root, padding=24)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Умный студент", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            frame, text="Домашний ПК готовит ответы, телефон слушает лекцию.", style="Hint.TLabel"
        ).pack(anchor="w", pady=(2, 12))
        preferences = self.preferences()
        self.lan = tk.BooleanVar(value=preferences.get("lan", False))
        self.search = tk.BooleanVar(value=preferences.get("search", True))
        modes = ttk.Frame(frame)
        modes.pack(fill="x", pady=(0, 10))
        self.tailscale_radio = ttk.Radiobutton(
            modes, text="Tailscale", variable=self.lan, value=False
        )
        self.tailscale_radio.pack(side="left")
        self.lan_radio = ttk.Radiobutton(
            modes, text="Локальная сеть / VPN", variable=self.lan, value=True
        )
        self.lan_radio.pack(side="left", padx=(14, 0))
        self.search_box = ttk.Checkbutton(
            modes, text="Запускать интернет-поиск", variable=self.search
        )
        self.search_box.pack(side="right")
        self.overall = tk.StringVar(value="Запуск начнётся автоматически…")
        ttk.Label(frame, textvariable=self.overall, wraplength=670).pack(anchor="w", pady=(0, 8))
        self.progress = ttk.Progressbar(frame, mode="indeterminate")
        self.progress.pack(fill="x", pady=(0, 10))
        self.components: dict[str, tk.StringVar] = {}
        grid = ttk.Frame(frame)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for row, (key, name) in enumerate(
            [
                ("llm", "Ответы · Qwen"),
                ("stt", "Речь · Whisper"),
                ("api", "Сервер"),
                ("search", "Интернет-поиск"),
                ("connection", "Подключение"),
            ]
        ):
            ttk.Label(grid, text=name, style="Hint.TLabel").grid(
                row=row, column=0, sticky="nw", padx=(0, 20), pady=5
            )
            value = tk.StringVar(value="Ожидает")
            self.components[key] = value
            ttk.Label(grid, textvariable=value, wraplength=480).grid(
                row=row, column=1, sticky="w", pady=5
            )
        ttk.Label(frame, text="Адрес для приложения на телефоне", style="Hint.TLabel").pack(
            anchor="w", pady=(12, 4)
        )
        address_row = ttk.Frame(frame)
        address_row.pack(fill="x")
        self.address = tk.StringVar()
        ttk.Entry(
            address_row, textvariable=self.address, state="readonly", font=("Segoe UI", 11)
        ).pack(side="left", fill="x", expand=True, ipady=5)
        ttk.Button(
            address_row, text="Копировать", command=lambda: self.copy(self.address.get())
        ).pack(side="left", padx=(8, 0))
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(16, 8))
        self.start_button = ttk.Button(
            actions, text="Запустить", command=self.start, style="Primary.TButton"
        )
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(
            actions, text="Остановить", command=self.stop, state="disabled"
        )
        self.stop_button.pack(side="left", padx=8)
        ttk.Button(
            actions,
            text="Скопировать токен",
            command=lambda: self.copy(manager.settings.app_token.get_secret_value()),
        ).pack(side="right")
        tools = ttk.Frame(frame)
        tools.pack(fill="x")
        ttk.Button(tools, text="Журнал", command=self.open_logs).pack(side="left")
        ttk.Button(tools, text="Настроить LAN…", command=self.setup_lan).pack(side="left", padx=8)
        self.hint = tk.StringVar(
            value="Крестик сворачивает окно. Для выхода используйте «Остановить»."
        )
        ttk.Label(frame, textvariable=self.hint, style="Hint.TLabel", wraplength=670).pack(
            anchor="w", pady=(12, 0)
        )
        self.root.protocol("WM_DELETE_WINDOW", self.root.iconify)
        self.root.after(100, self.pump)

    def preferences(self) -> dict:
        try:
            value = json.loads(
                (self.manager.runtime / "desktop-settings.json").read_text(encoding="utf-8")
            )
            return {"lan": value.get("lan") is True, "search": value.get("search", True) is True}
        except (OSError, ValueError, AttributeError):
            return {}

    def copy(self, value: str) -> None:
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self.hint.set("Скопировано. Токен храните у себя, не публикуйте его.")

    def controls(self, busy: bool) -> None:
        self.busy = busy
        self.start_button.configure(state="disabled" if busy else "normal")
        for control in (self.lan_radio, self.tailscale_radio, self.search_box):
            control.configure(state="disabled" if busy else "normal")
        if busy:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)

    def start(self) -> None:
        if self.busy:
            return
        self.failed_api_pid = None
        lan, search = self.lan.get(), self.search.get()
        (self.manager.runtime / "desktop-settings.json").write_text(
            json.dumps({"lan": lan, "search": search}), encoding="utf-8"
        )
        self.controls(True)
        self.stop_button.configure(state="normal", text="Остановить")
        self.address.set("")

        def work():
            try:
                self.manager.start(lan, search)
                self.messages.put(("done", "ready"))
            except Exception:
                self.messages.put(("done", "error"))

        threading.Thread(target=work, daemon=True).start()

    def stop(self) -> None:
        if not self.busy and not self.manager.owned:
            self.manager.client.close()
            self.root.destroy()
            return
        self.manager.cancel.set()
        self.stopping = True
        self.controls(True)
        self.overall.set("Останавливаю компоненты этого окна…")
        self.stop_button.configure(state="disabled")

        def work():
            try:
                self.manager.stop()
                self.messages.put(("stopped", ""))
            except Exception:
                self.messages.put(
                    ("stop_failed", "Не удалось остановить один из процессов. Откройте журнал.")
                )

        threading.Thread(target=work, daemon=True).start()

    def pump(self) -> None:
        while True:
            try:
                name, value = self.messages.get_nowait()
            except queue.Empty:
                break
            if name == "overall":
                self.overall.set(value)
            elif name == "address":
                self.address.set(value)
            elif name in self.components:
                self.components[name].set(value)
            elif name == "done":
                if self.stopping:
                    continue
                self.controls(False)
                if value == "ready":
                    self.progress.configure(value=100)
                self.stop_button.configure(
                    state="normal", text="Остановить" if self.manager.owned else "Закрыть"
                )
                if value == "ready" and not self.manager.owned:
                    self.hint.set(
                        "Сервисы уже были запущены ранее. Закрытие этого окна их не остановит."
                    )
            elif name == "stopped":
                self.stopping = False
                self.controls(False)
                self.stop_button.configure(state="normal", text="Закрыть")
                self.address.set("")
            elif name == "stop_failed":
                self.stopping = False
                self.controls(False)
                self.overall.set(value)
                self.stop_button.configure(state="normal", text="Остановить")
        process = self.manager.owned.get("api")
        if (
            not self.busy
            and process
            and process.poll() is not None
            and self.failed_api_pid != process.pid
        ):
            self.failed_api_pid = process.pid
            self.overall.set("Сервер остановился. Нажмите «Запустить» для восстановления.")
            self.components["api"].set("Не работает · подключение телефона недоступно")
            self.progress.configure(value=0)
        self.root.after(100, self.pump)

    def open_logs(self) -> None:
        subprocess.Popen(["explorer.exe", str(self.manager.runtime)], **hidden_options())

    def setup_lan(self) -> None:
        # This button explicitly invokes Windows UAC; ordinary launch needs no admin.
        from ctypes import wintypes

        shell = ctypes.WinDLL("shell32", use_last_error=True)
        shell.ShellExecuteW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        shell.ShellExecuteW.restype = wintypes.HINSTANCE
        result = shell.ShellExecuteW(
            None,
            "runas",
            "powershell.exe",
            '-NoProfile -ExecutionPolicy Bypass -File "'
            + str(ROOT / "scripts/enable_lan.ps1")
            + '"',
            str(ROOT),
            0,
        )
        self.hint.set(
            "Подтвердите запрос Windows, затем запустите режим LAN."
            if result and result > 32
            else "Настройка LAN не запущена; можно продолжить через Tailscale."
        )


def instance_guard():
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    name = "Local\\SmartStudent-" + hashlib.sha256(str(ROOT).encode()).hexdigest()[:16]
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        raise OSError("Cannot create launcher mutex")
    if ctypes.get_last_error() == 183:
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user.FindWindowW.restype = wintypes.HWND
        window = user.FindWindowW(None, TITLE)
        if window:
            user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user.SetForegroundWindow.argtypes = [wintypes.HWND]
            user.ShowWindow(window, 9)
            user.SetForegroundWindow(window)
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)
        return None
    return handle


def main() -> None:
    os.chdir(ROOT)
    handle = instance_guard() if os.name == "nt" else True
    if handle is None:
        return
    root = tk.Tk()
    try:
        settings = Settings()
    except Exception:
        root.withdraw()
        messagebox.showerror(
            "Умный студент",
            "Проверьте локальный .env. Для первого запуска выполните scripts/setup.ps1 -DownloadModels.",
            parent=root,
        )
        root.destroy()
        return
    manager = DesktopRuntime(ROOT, settings, lambda *_: None)
    window = LauncherWindow(root, manager)
    root.after(200, window.start)
    root.mainloop()


if __name__ == "__main__":
    main()
