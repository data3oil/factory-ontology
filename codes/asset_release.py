#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""asset_release.py — P3 资产版本发布协议（RELEASE_NOTES.md + manifest.json）。

每个版本目录写：
  * manifest.json：version / kb / created / summary / hash / assets /
    depends_on_actions / ontology_version / withdrawn（含撤回记录）
  * RELEASE_NOTES.md：可读发布说明

验收：任取一版可从 manifest 复现依赖；撤回记录随版本保存。
"""
import json
import os
from datetime import datetime

CODES_DIR = os.path.dirname(os.path.abspath(__file__))


def _load(path, default=None):
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    return default


def _dump(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _ontology_version():
    p = os.path.join(CODES_DIR, "..", "pyproject.toml")
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if s.startswith("version") and "=" in s:
                    return s.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return "unknown"


def _action_ids():
    out = []
    adir = os.path.join(CODES_DIR, "actions")
    if os.path.isdir(adir):
        for fn in sorted(os.listdir(adir)):
            if not fn.endswith(".action.json"):
                continue
            d = _load(os.path.join(adir, fn)) or {}
            if isinstance(d, dict) and d.get("action_id"):
                out.append(str(d["action_id"]))
    return out


def _render_notes(man):
    lines = [
        "# Release Notes — %s / %s" % (man.get("kb"), man.get("version")),
        "",
        "- 版本：%s" % man.get("version"),
        "- 摘要：%s" % man.get("summary"),
        "- 创建时间：%s" % man.get("created"),
        "- 内容哈希：%s" % man.get("hash"),
        "- 资产：%s" % ", ".join(sorted(k for k, v in (man.get("assets") or {}).items() if v)),
        "- 依赖 action：%s" % (", ".join(man.get("depends_on_actions") or []) or "无"),
        "- ontology 版本：%s" % man.get("ontology_version"),
        "",
        "## 撤回记录",
        "",
    ]
    wd = man.get("withdrawn") or {}
    events = wd.get("events") if isinstance(wd.get("events"), list) else []
    if not events:
        lines.append("暂无撤回记录。")
    else:
        for ev in events:
            lines.append("- %s｜原因：%s" % (ev.get("at"), ev.get("reason") or "-"))
        if wd.get("is_withdrawn"):
            lines.append("")
            lines.append("当前状态：已撤回（is_withdrawn=true）。")
    return "\n".join(lines) + "\n"


def write_release(vdir, kb, version, assets=None, hash="", summary=None,
                  actions=None, ontology_version=None, created=None, withdrawn=None):
    """写入/刷新某版本的 manifest.json 与 RELEASE_NOTES.md，返回 manifest 字典。"""
    os.makedirs(vdir, exist_ok=True)
    old = _load(os.path.join(vdir, "manifest.json"), {}) or {}
    if created is None:
        created = old.get("created") or datetime.now().isoformat()
    if withdrawn is None:
        withdrawn = old.get("withdrawn") or {"is_withdrawn": False, "events": []}
    man = {
        "version": version,
        "kb": kb,
        "created": created,
        "summary": summary or ("%s 语义资产快照 %s" % (kb, version)),
        "hash": hash,
        "assets": assets if isinstance(assets, dict) else (old.get("assets") or {}),
        "depends_on_actions": list(actions) if actions is not None else (old.get("depends_on_actions") or _action_ids()),
        "ontology_version": ontology_version or old.get("ontology_version") or _ontology_version(),
        "withdrawn": withdrawn,
    }
    _dump(os.path.join(vdir, "manifest.json"), man)
    with open(os.path.join(vdir, "RELEASE_NOTES.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_render_notes(man))
    return man


def read_release(vdir):
    return _load(os.path.join(vdir, "manifest.json"), None)


def set_withdrawn(vdir, is_withdrawn, reason=""):
    """更新撤回记录并刷新 manifest / RELEASE_NOTES；返回更新后的 manifest 或 None。"""
    man = read_release(vdir)
    if not isinstance(man, dict):
        return None
    wd = man.get("withdrawn") if isinstance(man.get("withdrawn"), dict) else {"is_withdrawn": False, "events": []}
    events = wd.get("events")
    if not isinstance(events, list):
        events = []
    wd["is_withdrawn"] = bool(is_withdrawn)
    if is_withdrawn:
        events.append({"at": datetime.now().isoformat(), "reason": reason or ""})
    wd["events"] = events
    man["withdrawn"] = wd
    _dump(os.path.join(vdir, "manifest.json"), man)
    with open(os.path.join(vdir, "RELEASE_NOTES.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_render_notes(man))
    return man


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        print(json.dumps(read_release(sys.argv[1]), ensure_ascii=False, indent=2))
