"""User permissions. Automatic recall uses recall_switch's per-installation marker."""
import os

DEFAULTS = {"AUTO_COLLECT": False, "DREAMING": False, "SELF_REMEMBER": False}
CLIENTS = ("codex", "dsh")
_TRUE = {"1", "true", "on", "yes"}
RETIRED = frozenset("""
CODEX_COLLECT DSH_COLLECT SESSION_DISTILL SESSION_HANDOFF ADAPTIVE_RECALL
RECALL_V2 RECALL_REWRITE METAMEM CONTEXT_ROUTE RERANK_FLASH RAW_ONLY DISTILL_SLICE
VALUE_GATE VALUE_GATE_UNION UNIFIED_GATE TIMELINE INVALIDATE_CHAIN TIMELINE_CONFIRM
HANDOFF_INJECT CLUSTER_SUMMARY ATOMIC_SPLIT CONSOLIDATE LAYERED_RETRIEVE
""".split())


def mode(name, value):
    if name == "CLIENT":
        client = (value or "").strip().lower()
        return client if client in CLIENTS else ""
    if name not in DEFAULTS:
        raise KeyError(name)
    return "1" if str(value).strip().lower() in _TRUE else "0"


def settings(entries=None):
    if entries is None:
        from llm import load_env
        entries = load_env()
    values, sources = {}, {}
    for name in (*DEFAULTS, "CLIENT"):
        key = "ENGRAM_" + name
        sources[name] = "环境变量" if key in os.environ else ("文件" if key in entries else "默认")
        values[name] = mode(name, os.environ.get(key, entries.get(key)))
    # Never silently give a second client access to the same installation.
    if sources["CLIENT"] == sources["AUTO_COLLECT"] == "默认":
        legacy = []
        for client in CLIENTS:
            key = "ENGRAM_" + client.upper() + "_COLLECT"
            if mode("AUTO_COLLECT", os.environ.get(key, entries.get(key))) == "1":
                legacy.append(client)
        if len(legacy) == 1:
            values.update(CLIENT=legacy[0], AUTO_COLLECT="1")
            src = "环境变量" if any("ENGRAM_"+c.upper()+"_COLLECT" in os.environ for c in CLIENTS) else "旧配置"
            sources.update(CLIENT=src, AUTO_COLLECT=src)
    return values, sources


def on(name):
    if name not in DEFAULTS:
        raise KeyError(name)
    return settings()[0][name] == "1"


def collecting(client):
    v = settings()[0]
    return client in CLIENTS and v["CLIENT"] == client and v["AUTO_COLLECT"] == "1"


def configured(key):
    from llm import load_env
    return bool((os.environ.get(key) or load_env().get(key) or "").strip())


class FrozenError(RuntimeError):
    """Hard changes require an explicit manual operation."""
