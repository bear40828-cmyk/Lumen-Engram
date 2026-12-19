"""Four everyday permissions. Keep the independent recall marker authoritative."""
import os
from pathlib import Path
import re
import tempfile

import flags
import recall_switch

ROOT = Path(__file__).resolve().parent
LABELS = {
    "AUTO_COLLECT": ("自动采集", "保存所选客户端的新对话，在本地提取偏好与决定。"),
    "AUTO_RECALL": ("自动召回", "新窗口读取近期记忆或交接摘录。日常优先本地检索，追问旧事时按需调用已配置的模型。"),
    "DREAMING": ("Dreaming", "采集后在后台整理近期记忆。会向 DeepSeek 发送用户原话和上次摘要，每库每天最多一次，按量计费。"),
    "SELF_REMEMBER": ("助手主动写入", "允许本地 MCP 助手写入待核候选。远程连接器的权限单独管理。"),
}
ASSIGN = re.compile(r"^([ \t]*ENGRAM_([A-Z0-9_]+)[ \t]*=[ \t]*)([^\r\n]*)")
CLIENT_NAMES = {"": "请选择客户端", "codex": "Codex", "dsh": "DSH"}


def read(path):
    return path.read_bytes() if path.exists() else None


def snapshot(data, root=ROOT):
    entries = {}
    for line in (data or b"").decode("utf-8-sig").splitlines():
        match = ASSIGN.match(line)
        if match:
            entries["ENGRAM_" + match[2]] = match[3].strip().strip("\"'")
    values, sources = flags.settings(entries)
    values["AUTO_RECALL"] = str(int(recall_switch.enabled(root)))
    sources["AUTO_RECALL"] = "本机"
    return values, sources


def save(path, original, edits, *, root=ROOT, expected_recall=None, migrate=False):
    values, sources = snapshot(original, root)
    if not edits and not migrate:
        return
    if read(path) != original or (expected_recall is not None and values["AUTO_RECALL"] != expected_recall):
        raise ValueError("设置已在其他地方修改，请重新载入")
    for name, value in edits.items():
        if name not in values or not isinstance(value,str) or sources[name] == "环境变量":
            raise ValueError("项目不可修改")
        if value not in (flags.CLIENTS if name == "CLIENT" else ("0", "1")):
            raise ValueError("取值无效")
    values.update(edits)
    if values["AUTO_COLLECT"] == "1" and not values["CLIENT"]:
        raise ValueError("请先选择采集客户端")
    data = original or b""
    newline = "\r\n" if b"\r\n" in data else "\n"
    bom = b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
    changes = {k:v for k,v in edits.items() if k != "AUTO_RECALL"}
    if sources["CLIENT"] == "旧配置" or migrate:
        for k in ("AUTO_COLLECT","CLIENT"):
            if sources[k] != "环境变量" and values[k]:
                changes[k] = values[k]
    lines = []
    for line in data.decode("utf-8-sig").splitlines(keepends=True):
        m = ASSIGN.match(line)
        if m and (m[2] in changes or (migrate and m[2] in flags.RETIRED)):
            continue
        lines.append(line)
    if changes and lines and not lines[-1].endswith(("\n","\r")):
        lines.append(newline)
    lines.extend(f"ENGRAM_{k}={v}{newline}" for k,v in changes.items())
    payload = bom + "".join(lines).encode("utf8")
    tmp = None
    before = recall_switch.enabled(root)
    try:
        if payload != data:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".env.", delete=False) as out:
                tmp = Path(out.name)
                out.write(payload)
            if read(path) != original:
                raise ValueError("文件已更改，请重新载入")
        if "AUTO_RECALL" in edits:
            recall_switch.set_enabled(edits["AUTO_RECALL"] == "1",root)
        if tmp:
            os.replace(tmp,path)
    except Exception:
        if "AUTO_RECALL" in edits and recall_switch.enabled(root) != before:
            recall_switch.set_enabled(before,root)
        raise
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def model_status(root=ROOT):
    import llm
    key = llm.load_env(root / ".lumen-hooks/deepseek.env").get("DIGEST_API_KEY")
    vector_env = llm.load_env(root / ".env.jev")
    return [
        ("Dreaming · DeepSeek Flash", "已配置密钥" if key else "未配置密钥"),
        ("向量检索", "已配置" if all(os.getenv(k) or vector_env.get(k) for k in ("CF_ACCOUNT_ID","CF_API_TOKEN")) else "未配置"),
        ("模型精排", "已配置" if llm.routes_for("rerank_flash") else "未配置"),
        *[(label, "已指定模型" if flags.configured(k) else "未指定模型")
          for k,label in (("REWRITE_MODEL","深度查询改写"), ("TIMELINE_MODEL","蒸馏时新旧比对"),
                          ("TIMELINE_CONFIRM_MODEL","冲突复核"), ("CLUSTER_MODEL","夜间归纳"))],
    ]


def panel(path):
    import tkinter as tk
    from tkinter import ttk, messagebox
    win = tk.Tk()
    win.title("Lumen · 记忆设置")
    shell = ttk.Frame(win,padding=18)
    shell.pack(fill="both",expand=True)
    tabs = ttk.Notebook(shell)
    tabs.pack(fill="both",expand=True)
    daily, setup, tools = [ttk.Frame(tabs,padding=18) for _ in range(3)]
    for page,title in zip((daily,setup,tools),("日常设置","客户端与模型","维护工具")):
        tabs.add(page,text="  "+title+"  ")
    fields, widgets = {}, {}
    baseline = {}
    original = None
    status = ttk.Label(shell,wraplength=570)
    def changes():
        return {k:v.get() for k,v in fields.items() if v.get()!=baseline.get(k)}
    def update(*_):
        if not baseline:
            return
        n = len(changes())
        status.config(text=f"有 {n} 项未保存" if n else "当前客户端  "+CLIENT_NAMES[fields["CLIENT"].get()])
        submit.config(state="normal" if n else "disabled")
    for i,(k,(label,detail)) in enumerate(LABELS.items()):
        field = fields[k] = tk.StringVar()
        field.trace_add("write",update)
        widget = widgets[k] = ttk.Checkbutton(daily,text=label,variable=field)
        widget.grid(row=i,column=0,sticky="nw",pady=14,padx=(0,24))
        ttk.Label(daily,text=detail,wraplength=380,justify="left").grid(row=i,column=1,sticky="w",pady=14)
    fields["CLIENT"] = tk.StringVar()
    fields["CLIENT"].trace_add("write",update)
    ttk.Label(setup,text="本库使用的客户端").pack(anchor="w")
    row = ttk.Frame(setup)
    row.pack(anchor="w",pady=8)
    for c in flags.CLIENTS:
        ttk.Radiobutton(row,text=CLIENT_NAMES[c],variable=fields["CLIENT"],value=c).pack(side="left",padx=10)
    ttk.Label(setup,text="更换客户端不会清空库。不同助手请分别安装。").pack(anchor="w")
    models = ttk.Label(setup,justify="left")
    models.pack(anchor="w",pady=10)
    ttk.Label(setup,text=f"模型配置文件  {path}",wraplength=520).pack(anchor="w")
    ttk.Button(setup,text="打开配置所在文件夹",command=lambda:os.startfile(str(path.parent))).pack(anchor="w",pady=8)
    ttk.Label(tools,wraplength=500,justify="left",text=(
        "夜间归纳、旧事实拆分与撤回属于独立维护操作。这里不会启动任务或改写数据库。\n\n"
        "拆分前先复制数据库，在副本中预览。具体命令和备份步骤见使用说明。")).pack(anchor="w")
    ttk.Button(tools,text="查看使用说明",command=lambda:os.startfile(str(ROOT/"README.md"))).pack(anchor="w",pady=12)
    def reload_file():
        nonlocal original,baseline
        try:
            original = read(path)
            baseline, sources = snapshot(original)
            for k,v in fields.items():
                v.set(baseline[k])
                disabled = sources[k] == "环境变量"
                for w in (row.winfo_children() if k=="CLIENT" else [widgets[k]]):
                    w.config(state="disabled" if disabled else "normal")
            models.config(text="\n".join(f"{k}    {v}" for k,v in model_status())+"\n仅检查配置，未联网验证。")
            update()
        except (OSError,ValueError) as exc:
            messagebox.showerror("读取失败",str(exc),parent=win)
    def apply():
        edits = changes()
        try:
            if edits.get("DREAMING")=="1":
                if fields["AUTO_COLLECT"].get()!="1" or not fields["CLIENT"].get():
                    raise ValueError("请先选择客户端并开启自动采集")
                if model_status()[0][1]!="已配置密钥":
                    raise ValueError("请先配置 .lumen-hooks/deepseek.env 中的 DIGEST_API_KEY")
                if not messagebox.askyesno("启用付费整理", "将向 DeepSeek 发送最近 14 天内尚未整理的用户原话和上次摘要，按量计费。确认启用？", parent=win):
                    return
            if "CLIENT" in edits and baseline["CLIENT"] and not messagebox.askyesno("更换客户端","新客户端将访问同一记忆库。确认切换？",parent=win):
                return
            save(path,original,edits,expected_recall=baseline["AUTO_RECALL"],migrate=True)
            reload_file()
        except (OSError,ValueError) as exc:
            messagebox.showerror("保存失败",str(exc),parent=win)
    def discard():
        return not changes() or messagebox.askyesno("放弃修改","放弃未保存的修改吗？",parent=win)
    win.protocol("WM_DELETE_WINDOW",lambda:discard() and win.destroy())
    status.pack(anchor="w",pady=10)
    footer=ttk.Frame(shell)
    footer.pack(fill="x")
    submit=ttk.Button(footer,text="保存修改",command=apply,state="disabled")
    submit.pack(side="right")
    ttk.Button(footer,text="重新载入",command=lambda:discard() and reload_file()).pack(side="right",padx=8)
    reload_file()
    win.mainloop()


if __name__ == "__main__":
    os.chdir(ROOT)
    import persona
    panel(Path(persona.env_file()).resolve())
