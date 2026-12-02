#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""list_axiom_classes.py — 列出某库的类名与当前种子角色识别结果。

给 _seed.json 的 overrides[kb] 配置用：先跑这个看该库有哪些类、哪些被词表认出来了，
再把认不出的类显式映射到角色。

用法：
  python scripts/list_axiom_classes.py              # 列出全部 21 个库
  python scripts/list_axiom_classes.py --kb ship    # 只看一个库
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))
import axiom_service as ax  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", default=None)
    a = ap.parse_args()
    seed = ax.load_seed()
    roles = seed.get("roles") or {}
    overrides = (seed.get("overrides") or {})
    kbs = json.load(open(os.path.join(ROOT, "codes", "config", "kbs.json"),
                         encoding="utf-8")).get("kbs", {})
    names = [a.kb] if a.kb else sorted(kbs)
    for kb in names:
        triples, _ = ax._triples(kb)
        classes = sorted(ax._classes(triples))
        ov = overrides.get(kb) or {}
        lines = []
        for c in classes:
            hit = ov.get(c) or ax._role_of(c, roles)
            lines.append("    %-40s -> %s" % (c, hit or "(未识别)"))
        print("[%s] %d 类" % (kb, len(classes)))
        if lines:
            print("\n".join(lines))
        print("")


if __name__ == "__main__":
    main()
