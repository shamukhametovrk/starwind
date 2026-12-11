"""Tkinter setup and status window for the Windows collector."""
from __future__ import annotations

import json
import locale
import os
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .agent import Collector
from .api import ApiError, GazeApi
from .store import QueueStore
from .token_vault import TokenVault


def data_dir() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Gaze"
    root.mkdir(parents=True, exist_ok=True)
    return root


def default_language() -> str:
    try:
        value = locale.getlocale()[0] or ""
    except (ValueError, TypeError):
        value = ""
    if not value:
        value = os.environ.get("LANG", "")
    return "ru" if value.lower().startswith("ru") else "en"


class GazeWindow:
    TEXT = {
        "en": {"Gaze Windows agent": "Gaze Windows agent", "Gaze API URL": "Gaze API URL", "Password": "Password",
               "Sign in": "Sign in", "Sign out": "Sign out", "Quit": "Quit",
               "Allow Gaze to record the foreground app": "Allow Gaze to record the foreground app",
               "Queue: {} pending, {} rejected": "Queue: {} pending, {} rejected",
               "This app reads the foreground process name only.": "This app reads the foreground process name only.",
               "Разрешите сбор активности": "Allow activity collection", "Ожидается подключение к системе": "Waiting for Gaze connection",
               "Сбор активен": "Collection active", "Устройство заблокировано": "Device is locked",
               "Устройство спит": "Device is sleeping",
               "Ожидается активное приложение": "Waiting for a foreground app", "Incorrect password": "Incorrect password",
               "Connection error": "Connection error", "Connecting…": "Connecting…", "Signing out…": "Signing out…",
               "Signed out locally": "Signed out locally", "Enter your Gaze password.": "Enter your Gaze password."},
        "ru": {"Gaze Windows agent": "Агент Gaze для Windows", "Gaze API URL": "Адрес API Gaze", "Password": "Пароль",
               "Sign in": "Войти", "Sign out": "Выйти", "Quit": "Завершить работу",
               "Allow Gaze to record the foreground app": "Разрешить Gaze записывать активное приложение",
               "Queue: {} pending, {} rejected": "В очереди: {} ожидают, {} отклонены",
               "This app reads the foreground process name only.": "Приложение читает только имя активного процесса.",
               "Разрешите сбор активности": "Разрешите сбор активности", "Ожидается подключение к системе": "Ожидается подключение к системе",
               "Сбор активен": "Сбор активен", "Устройство заблокировано": "Устройство заблокировано",
               "Устройство спит": "Устройство спит",
               "Ожидается активное приложение": "Ожидается активное приложение", "Incorrect password": "Неверный пароль",
               "Connection error": "Ошибка подключения", "Connecting…": "Подключение…", "Signing out…": "Выполняется выход…",
               "Signed out locally": "Выход выполнен на устройстве", "Enter your Gaze password.": "Введите пароль Gaze."}}

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Gaze Windows agent")
        self.root.geometry("440x300")
        self.root.minsize(420, 270)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.config_path = data_dir() / "settings.json"
        try:
            self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.config = {}
        self.api = GazeApi(self.config.get("api_url", "https://localhost/api/v1"))
        self.store = QueueStore(data_dir() / "queue.sqlite3")
        self.vault = TokenVault(data_dir() / "session.dpapi")
        self.api.token = self.vault.load()
        self.collector = Collector(self.store, self.api)
        self._worker = None
        self._closing = False
        self._agent_thread = None
        self.language = tk.StringVar(value=self.config.get("language", default_language()))
        self._build()
        self._install_power_listener()
        self.collector.set_allowed(bool(self.config.get("consent", False)))
        if self.config.get("consent"):
            self.consent_var.set(True)
        self.root.after(500, self._refresh)

    def _build(self):
        pad = {"padx": 12, "pady": 5}
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill="both", expand=True)
        self.heading_label = ttk.Label(frame, text=self.t("Gaze Windows agent"), font=("Segoe UI", 15, "bold"))
        self.heading_label.pack(anchor="w", **pad)
        lang = ttk.Combobox(frame, textvariable=self.language, values=("en", "ru"), state="readonly", width=6)
        lang.pack(anchor="e")
        lang.bind("<<ComboboxSelected>>", lambda _event: (self._save(), self._rebuild_labels()))
        self.url_label = ttk.Label(frame, text=self.t("Gaze API URL"))
        self.url_label.pack(anchor="w", **pad)
        self.url_var = tk.StringVar(value=self.api.base_url)
        self.url_entry = ttk.Entry(frame, textvariable=self.url_var)
        self.url_entry.pack(fill="x", **pad)
        auth = ttk.Frame(frame)
        auth.pack(fill="x", **pad)
        self.password_label = ttk.Label(auth, text=self.t("Password"))
        self.password_label.pack(side="left")
        self.password = ttk.Entry(auth, show="•", width=28)
        self.password.pack(side="left", padx=8, fill="x", expand=True)
        self.login_button = ttk.Button(auth, text=self.t("Sign in"), command=self.login)
        self.login_button.pack(side="right")
        self.consent_var = tk.BooleanVar(value=False)
        self.consent = ttk.Checkbutton(frame, text=self.t("Allow Gaze to record the foreground app"), variable=self.consent_var,
                                       command=self.toggle_consent)
        self.consent.pack(anchor="w", **pad)
        self.status = ttk.Label(frame, text=self.collector.status, wraplength=390)
        self.status.pack(anchor="w", **pad)
        self.queue = ttk.Label(frame, text=self.t("Queue: 0 pending, 0 rejected"))
        self.queue.pack(anchor="w", **pad)
        row = ttk.Frame(frame)
        row.pack(fill="x", **pad)
        self.logout_button = ttk.Button(row, text=self.t("Sign out"), command=self.logout)
        self.logout_button.pack(side="left")
        self.quit_button = ttk.Button(row, text=self.t("Quit"), command=self.quit_app)
        self.quit_button.pack(side="right")
        self.privacy = ttk.Label(frame, text=self.t("This app reads the foreground process name only."), foreground="#666")
        self.privacy.pack(anchor="w", **pad)

    def _install_power_listener(self):
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes

        self.root.update_idletasks()
        user32 = ctypes.windll.user32
        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        hwnd = wintypes.HWND(self.root.winfo_id())
        self._old_wndproc = get_long(hwnd, -4)  # GWLP_WNDPROC
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPARAM)
        call_proc = user32.CallWindowProcW
        call_proc.argtypes = [ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        call_proc.restype = ctypes.c_ssize_t

        def wndproc(window, message, wparam, lparam):
            if message == 0x0218:  # WM_POWERBROADCAST
                if wparam == 0x0004:  # PBT_APMSUSPEND
                    self.collector.system_suspend()
                elif wparam in (0x0007, 0x0012):  # PBT_APMRESUMESUSPEND / AUTOMATIC
                    self.collector.system_resume()
            return call_proc(self._old_wndproc, window, message, wparam, lparam)

        self._wndproc_callback = callback_type(wndproc)
        set_long(hwnd, -4, ctypes.cast(self._wndproc_callback, ctypes.c_void_p).value)
        self._wndproc_handle = hwnd

    def _restore_power_listener(self):
        if sys.platform == "win32" and hasattr(self, "_wndproc_callback"):
            import ctypes
            user32 = ctypes.windll.user32
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t
            set_long(self._wndproc_handle, -4, self._old_wndproc)

    def t(self, value):
        lang = self.language.get() if self.language.get() in self.TEXT else "en"
        return self.TEXT[lang].get(value, value)

    def _rebuild_labels(self):
        self.root.title(self.t("Gaze Windows agent"))
        self.heading_label.configure(text=self.t("Gaze Windows agent"))
        self.url_label.configure(text=self.t("Gaze API URL"))
        self.password_label.configure(text=self.t("Password"))
        self.login_button.configure(text=self.t("Sign in"))
        self.logout_button.configure(text=self.t("Sign out"))
        self.quit_button.configure(text=self.t("Quit"))
        self.consent.configure(text=self.t("Allow Gaze to record the foreground app"))
        self.privacy.configure(text=self.t("This app reads the foreground process name only."))

    def _save(self):
        self.config["api_url"] = self.url_var.get().strip().rstrip("/")
        self.config["consent"] = bool(self.consent_var.get())
        self.config["language"] = self.language.get()
        self.config_path.write_text(json.dumps(self.config, indent=2), encoding="utf-8")

    def toggle_consent(self):
        self.collector.set_allowed(bool(self.consent_var.get()))
        self._save()

    def login(self):
        if self._worker and self._worker.is_alive():
            return
        password = self.password.get()
        self.password.delete(0, tk.END)
        if not password:
            messagebox.showinfo("Gaze", self.t("Enter your Gaze password."))
            return
        self.api.base_url = self.url_var.get().strip().rstrip("/")
        self._save()
        self.login_button.configure(state="disabled")
        self.status.configure(text="Connecting…")

        def work():
            try:
                self.collector.login(password)
                self.vault.save(self.api.token)
            except ApiError as exc:
                self.collector.status = "Incorrect password" if exc.status == 401 else "Connection error"
            except Exception:
                self.collector.status = "Connection error"
            finally:
                self.root.after(0, lambda: self.login_button.configure(state="normal"))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def logout(self):
        if not self.api.token:
            self.collector.status = "Signed out locally"
            return
        self.collector.status = "Signing out…"
        def work():
            self.collector.logout()
            self.vault.save(None)
        threading.Thread(target=work, daemon=True).start()

    def _refresh(self):
        if self._closing:
            return
        if self.api.token is None:
            self.vault.save(None)
        self.status.configure(text=self.t(self.collector.status))
        items = self.store.all()
        pending = sum(item["state"] == "pending" for item in items)
        rejected = len(items) - pending
        self.queue.configure(text=self.t("Queue: {} pending, {} rejected").format(pending, rejected))
        self.root.after(500, self._refresh)

    def run(self):
        def loop():
            while not self._closing:
                self.collector.tick()
                time.sleep(1)
        self._agent_thread = threading.Thread(target=loop, daemon=True)
        self._agent_thread.start()
        self.root.mainloop()

    def close(self):
        # Keep the agent running while its taskbar window is minimized.
        self.root.iconify()

    def quit_app(self):
        # Stop local collection without changing the server session or discarding queued data.
        self._closing = True
        self.root.after(100, self._finish_quit)

    def _finish_quit(self):
        if self._agent_thread and self._agent_thread.is_alive():
            self.root.after(100, self._finish_quit)
            return
        self.collector._finish("collector_stopped")
        self.collector.running = False
        self.store.close()
        self._restore_power_listener()
        self.root.destroy()


def main():
    GazeWindow().run()
