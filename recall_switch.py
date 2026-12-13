"""Local, per-installation switch for automatic per-message recall."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def enabled(root=ROOT):
    try:
        (Path(root) / ".lumen-hooks" / "recall.disabled").lstat()
    except FileNotFoundError:
        return True
    return False


def set_enabled(on, root=ROOT):
    marker = Path(root) / ".lumen-hooks" / "recall.disabled"
    if on:
        marker.unlink(missing_ok=True)
    else:
        marker.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            marker.touch(exist_ok=False)
        except FileExistsError:
            pass


def panel(parent=None):
    import tkinter as tk
    from tkinter import messagebox

    window = tk.Toplevel(parent) if parent else tk.Tk()
    if parent:
        window.transient(parent)
        window.grab_set()
    window.title("Lumen · 自动召回")
    window.resizable(False, False)
    state = tk.Label(window, font=("Microsoft YaHei UI", 15, "bold"))
    state.pack(padx=30, pady=(22, 8))
    tk.Label(window, text="从下一条消息生效，关闭后不再自动检索和注入记忆。\n手动查询、导入和蒸馏不受影响。").pack(padx=24)
    buttons = tk.Frame(window)
    buttons.pack(pady=20)

    def refresh():
        on = enabled()
        state.config(text="自动召回已开启" if on else "自动召回已关闭",
                     fg="#087558" if on else "#655d56")
        start.config(state="disabled" if on else "normal")
        stop.config(state="normal" if on else "disabled")

    def change(on):
        try:
            set_enabled(on)
            refresh()
        except OSError as exc:
            messagebox.showerror("无法切换自动召回", str(exc), parent=window)

    start = tk.Button(buttons, text="开启", width=12, command=lambda: change(True))
    stop = tk.Button(buttons, text="关闭", width=12, command=lambda: change(False))
    start.pack(side="left", padx=6)
    stop.pack(side="left", padx=6)
    refresh()
    if parent:
        parent.wait_window(window)
    else:
        window.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("on", "off", "status", "panel"), nargs="?", default="status")
    action = parser.parse_args().action
    if action == "panel":
        panel()
    else:
        if action != "status":
            set_enabled(action == "on")
        print("on" if enabled() else "off")
