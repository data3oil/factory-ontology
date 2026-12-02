#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify.py — 5 分钟自检：不启服务、不调模型、零第三方依赖。

直接 import 问答引擎核心，用仓库自带的确定性题库跑一遍，输出命中率与编造数。
任何人 clone 仓库后跑 `python demo/eval-page/verify.py` 即可复现页面上的数字。

退出码：0 = 命中率与编造数均达基线；1 = 退化；2 = 环境/依赖问题。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CODES = os.path.join(ROOT, "codes")
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, CODES)
sys.path.insert(0, SCRIPTS)

BASELINE = {
    "answerable": 250,
    "hit_rate": 1.0,
    "fabricate": 0,
    "wrong": 0,
}


def main():
    try:
        import eval_qa  # 复用仓库既有评测器，避免两套口径
    except Exception as e:
        print(json.dumps({"ok": False, "error": "无法导入 eval_qa: %s" % e}, ensure_ascii=False))
        return 2

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_last_run.json")
    # eval_qa.main 接受 argv；这里直接构造，保持与 scripts/eval_qa.py 同一入口
    old_argv = sys.argv
    try:
        sys.argv = ["eval_qa.py", "--out", out_path, "--quiet"]
        try:
            rc = eval_qa.main()
        except SystemExit as e:
            rc = e.code or 0
    finally:
        sys.argv = old_argv

    if not os.path.exists(out_path):
        print(json.dumps({"ok": False, "error": "评测未产出结果文件"}, ensure_ascii=False))
        return 2
    with open(out_path, encoding="utf-8") as f:
        data = json.load(f)

    ov = data.get("overall", {})
    result = {
        "ok": True,
        "engine": data.get("engine"),
        "total": ov.get("total"),
        "answerable": ov.get("answerable"),
        "hit": ov.get("hit"),
        "hit_rate": ov.get("hit_rate"),
        "miss": ov.get("miss"),
        "wrong": ov.get("wrong"),
        "noans": ov.get("noans"),
        "refuse_ok": ov.get("refuse_ok"),
        "fabricate": ov.get("fabricate"),
        "per_kb": data.get("per_kb", {}),
        "baseline": BASELINE,
        "verdict": "PASS" if (ov.get("hit_rate", 0) >= BASELINE["hit_rate"]
                              and ov.get("fabricate", 1) == 0
                              and ov.get("wrong", 1) == 0) else "DEGRADED",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
