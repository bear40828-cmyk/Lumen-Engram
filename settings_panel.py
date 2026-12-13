"""Local settings editor. Only registered feature flags are editable."""
import os
from pathlib import Path
import re
import tempfile

import flags
import recall_switch

GROUPS = {
    "召回与排序": {
        "RECALL_V2": ("召回路径", "旧版用规则路由，混合按需切换，新版需要精排接口。"),
        "RECALL_REWRITE": ("改写查询", "仅混合模式按需改写，可能增加模型调用。"),
        "METAMEM": ("证据检查", "检查召回内容是否足够、是否有冲突。"),
        "CONTEXT_ROUTE": ("人物排序", "按对话中提到的人调整混合检索排序。"),
        "RERANK_FLASH": ("轻量精排", "优先选用 RERANK_FLASH_MODEL。"),
    },
    "采集与蒸馏": {
        "RAW_ONLY": ("只存原话", "采集时先存证据，建议搭配切片蒸馏。"),
        "DISTILL_SLICE": ("切片蒸馏", "采集脚本在会话安静后分批提取记忆。"),
        "VALUE_GATE": ("记忆筛选", "额外检查价值、角色和引文，限制每批数量。"),
        "VALUE_GATE_UNION": ("补充抽取", "筛选开启后再调旧模型提示词，导入聊天除外。"),
        "UNIFIED_GATE": ("模型分类", "用模型进行分类和晋升，只存原话时不晋升。"),
    },
    "更新与交接": {
        "TIMELINE": ("新旧比对", "用模型判断旧事实是否被新事实取代。"),
        "INVALIDATE_CHAIN": ("过时标记", "配合新旧比对写入标记，保留原始事实。"),
        "TIMELINE_CONFIRM": ("二次复核", "对初判命中的内容再调用一次模型。"),
        "SELF_REMEMBER": ("助手自记", "开放 MCP 自记工具，写入待核候选。"),
        "HANDOFF_INJECT": ("开场交接", "需接入交接钩子，独立于逐条自动召回。"),
    },
    "维护与兼容": {
        "CLUSTER_SUMMARY": ("夜间归纳", "需向量、CLUSTER_MODEL 和单独调度。"),
        "ATOMIC_SPLIT": ("拆分旧事实", "实验功能，只建议在副本中运行。"),
        "CONSOLIDATE": ("旧版巩固", "允许旧版巩固脚本运行，可能改变记忆状态。"),
        "LAYERED_RETRIEVE": ("旧版分层检索", "用于回滚或对照，替代默认的混合检索。"),
    },
}
LABELS = {k: label for group in GROUPS.values() for k, (label, _) in group.items()}
MODES = {"0": "旧版", "hybrid": "混合", "1": "新版"}
ASSIGN = re.compile(r"^([ \t]*ENGRAM_([A-Z0-9_]+)[ \t]*=[ \t]*)([^\r\n]*)")


def warnings(values):
    pairs = [
        ("RECALL_REWRITE", "RECALL_V2", "hybrid"),
        ("VALUE_GATE_UNION", "VALUE_GATE", "1"),
        ("TIMELINE_CONFIRM", "TIMELINE", "1"),
        ("INVALIDATE_CHAIN", "TIMELINE", "1"),
        ("UNIFIED_GATE", "RAW_ONLY", "0"),
    ]
    notes = []
    for child, parent, mode in pairs:
        if values[child] == "1" and values[parent] != mode:
            state = MODES[mode] if parent == "RECALL_V2" else ("开" if mode == "1" else "关")
            notes.append(f"{LABELS[child]}需将{LABELS[parent]}设为{state}")
    return notes


def read(path):
    return path.read_bytes() if path.exists() else None


def snapshot(data):
    entries = {}
    for line in (data or b"").decode("utf-8").splitlines():
        match = ASSIGN.match(line)
        if match and match[2] in flags.DEFAULTS:
            entries[match[2]] = match[3].strip("\"'")
    values, sources = {}, {}
    for name in flags.DEFAULTS:
        key = "ENGRAM_" + name
        sources[name] = "环境变量" if key in os.environ else ("文件" if name in entries else "默认")
        values[name] = flags.mode(name, os.environ.get(key, entries.get(name)))
    return values, sources


def save(path, original, edits):
    if not edits:
        return
    lines = (original or b"").decode("utf-8").splitlines(keepends=True)
    newline = "\r\n" if b"\r\n" in (original or b"") else "\n"
    positions = {}
    for i, line in enumerate(lines):
        match = ASSIGN.match(line)
        if match:
            positions[match[2]] = (i, match)
    for name, value in edits.items():
        if name not in flags.DEFAULTS or flags.mode(name, value) != value:
            raise ValueError("开关名称或取值无效")
        if "ENGRAM_" + name in os.environ:
            raise ValueError(f"{name} 已由环境变量指定")
        if name in positions:
            i, match = positions[name]  # Match llm.load_env: last assignment wins.
            lines[i] = match[1] + value + lines[i][match.end():]
        else:
            if lines and not lines[-1].endswith(("\r", "\n")):
                lines.append(newline)
            lines.append(f"ENGRAM_{name}={value}{newline}")
    payload = "".join(lines).encode("utf-8")
    if read(path) != original:
        raise ValueError("配置已被其他程序修改，请重新载入。")
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".env.", delete=False)
    temp = Path(tmp.name)
    try:
        with tmp:
            tmp.write(payload)
        if read(path) != original:
            raise ValueError("配置已被其他程序修改，请重新载入。")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def panel(path):
    import tkinter as tk
    from tkinter import ttk, messagebox

    win = tk.Tk()
    win.title("Lumen · 功能设置")
    shell = ttk.Frame(win, padding=16)
    shell.pack(fill="both", expand=True)
    header = ttk.Frame(shell)
    header.pack(fill="x", pady=(0, 10))
    ttk.Label(header, text="功能设置", font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")

    def refresh_master():
        master.config(text="自动召回已开启" if recall_switch.enabled() else "自动召回已关闭")

    def open_master():
        recall_switch.panel(win)
        refresh_master()

    master = ttk.Label(header)
    ttk.Button(header, text="独立召回开关", command=open_master).pack(side="right")
    master.pack(side="right", padx=10)
    win.bind("<FocusIn>", lambda event: refresh_master() if event.widget is win else None)
    refresh_master()
    ttk.Label(shell, text=f"配置文件   {path}", wraplength=690).pack(anchor="w", pady=(0, 10))
    tabs = ttk.Notebook(shell)
    tabs.pack(fill="both", expand=True)
    fields, widgets, origins = {}, {}, {}
    original, baseline = None, {}
    status = ttk.Label(shell, wraplength=680)

    def values():
        return {name: var.get() for name, var in fields.items()}

    def changes():
        return {k: v for k, v in values().items() if baseline[k] != v}

    def update(*_):
        if not baseline:
            return
        pending = changes()
        notes = warnings(values())
        status.config(text="  ·  ".join([f"{len(pending)} 项未保存", *notes]),
                      foreground="#9a4800" if notes else "#405568")
        submit.config(state="normal" if pending else "disabled")

    for group, items in GROUPS.items():
        page = ttk.Frame(tabs, padding=12)
        tabs.add(page, text="  " + group + "  ")
        page.columnconfigure(2, weight=1)
        for i, (name, (label, detail)) in enumerate(items.items()):
            var = fields[name] = tk.StringVar(value="0")
            var.trace_add("write", update)
            title = ttk.Frame(page)
            title.grid(row=i, column=0, sticky="w", pady=8)
            ttk.Label(title, text=label).pack(anchor="w")
            ttk.Label(title, text=name, foreground="#596779").pack(anchor="w")
            options = ttk.Frame(page)
            options.grid(row=i, column=1, sticky="w", padx=12)
            if name == "RECALL_V2":
                for key, caption in MODES.items():
                    ttk.Radiobutton(options, text=caption, variable=var, value=key).pack(side="left")
            else:
                ttk.Checkbutton(options, text="开启", variable=var, onvalue="1", offvalue="0").pack()
            widgets[name] = options.winfo_children()
            ttk.Label(page, text=detail, wraplength=295).grid(row=i, column=2, sticky="w")
            origins[name] = ttk.Label(page, foreground="#596779")
            origins[name].grid(row=i, column=3, padx=(10, 0))

    def reload_file():
        nonlocal original, baseline
        try:
            data = read(path)
            current, sources = snapshot(data)
        except (OSError, UnicodeError) as exc:
            messagebox.showerror("无法读取配置", str(exc), parent=win)
            return
        original, baseline = data, current
        for k, field in fields.items():
            field.set(current[k])
            origins[k].config(text=sources[k])
            for widget in widgets[k]:
                widget.config(state="disabled" if sources[k] == "环境变量" else "normal")
        update()

    def apply():
        notes = warnings(values())
        if notes and not messagebox.askyesno("依赖提示", "\n".join(notes) + "\n仍要保存吗？", parent=win):
            return
        try:
            save(path, original, changes())
        except (OSError, ValueError) as exc:
            messagebox.showerror("未能保存", str(exc), parent=win)
            return
        reload_file()

    def discard():
        return not baseline or not changes() or messagebox.askyesno("放弃修改", "放弃未保存的修改吗？", parent=win)

    win.protocol("WM_DELETE_WINDOW", lambda: discard() and win.destroy())
    status.pack(anchor="w", pady=10)
    footer = ttk.Frame(shell)
    footer.pack(fill="x")
    ttk.Label(footer, text="只保存改动项，不启动任务。").pack(side="left")
    submit = ttk.Button(footer, text="保存修改", command=apply, state="disabled")
    submit.pack(side="right")
    ttk.Button(footer, text="重新载入", command=lambda: discard() and reload_file()).pack(side="right", padx=8)
    reload_file()
    win.mainloop()


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    import persona
    panel(Path(persona.env_file()).resolve())
