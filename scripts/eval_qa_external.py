#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""eval_qa_external.py — 外部问法评测集（不改被测引擎，只换"人怎么问"）

为什么单开一套：
  仓库原有的 scripts/eval_qa.py 是**确定性生成**的题集（问法与词典同源），
  250/250 是"自己考自己"。这一套的问题由人按真实台账改写，只保留台账里
  真有的东西；标准答案**不取自问答引擎**，而是直接用 csv 模块从原始 CSV 算出来
  （计数/去重/极值/求和/按条件取标签），所以引擎答错、答不出、编造都能被区分开。

判分口径与 eval_qa.py 一致，不合并成单一百分比：
  命中 hit / 未命中 miss（诚实拒答）/ 误答 wrong（给了答案但错）/ 编造 fabricate

用法：
  python scripts/eval_qa_external.py                 # 跑全部 KB
  python scripts/eval_qa_external.py --kb valve      # 只跑阀门
  python scripts/eval_qa_external.py --json out.json # 明细落盘
依赖：仅标准库 + 本仓 codes/ 下的问答引擎。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CODES = os.path.join(ROOT, "codes")
if CODES not in sys.path:
    sys.path.insert(0, CODES)

# ---------------------------------------------------------------- 题集（与脚本解耦）
# 2026-12-15：题集从脚本里抽到 qa_external_questions.jsonl；本脚本只读题集，
# 不改 golden 算法、不改判分口径。加题 = PR 往 JSONL 加一行，不许改 golden 规则。
# 每行字段：kb / question / type / golden_rule(op+表+列+条件) / source。
# op 说明：count 行数 / n_distinct 去重计数 / max_val 最大值 / min_val 最小值 /
#          sum_val 求和 / set 全部去重值 / label_max 取最大值那行的标签 /
#          label_where 按条件取标签 / count_where 按条件计数 / cell 定点取值 / none 库里没有
QUESTIONS_FILE = os.path.join(HERE, "qa_external_questions.jsonl")


def load_questions(path=QUESTIONS_FILE):
    """读 JSONL 题集，按 kb 分组。golden_rule 保持 dict 原样交给 golden()。"""
    sets = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            sets.setdefault(row["kb"], []).append((row["question"], row["golden_rule"]))
    return sets

# ---------------------------------------------------------------- golden 计算
def _rows(kb: str, table: str) -> list:
    cfg = _kb_cfg(kb)
    path = os.path.join(CODES, cfg.get("data_dir", "data_%s" % kb), table + ".csv")
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _kb_cfg(kb: str) -> dict:
    with open(os.path.join(CODES, "config", "kbs.json"), encoding="utf-8") as f:
        raw = json.load(f)
    return (raw.get("kbs") or raw)[kb]


def _num(s) -> float:
    return float(str(s).strip())


def golden(kb: str, spec: dict):
    """按 op 从原始 CSV 算出标准答案（与问答引擎无关）。"""
    op = spec["op"]
    if op == "none":
        return None
    rows = _rows(kb, spec["table"])
    if op == "count":
        return float(len(rows))
    if op == "count_where":
        return float(sum(1 for r in rows if str(r.get(spec["col"])) == str(spec["val"])))
    if op == "n_distinct":
        return float(len({str(r.get(spec["col"])) for r in rows}))
    if op == "set":
        return sorted({str(r.get(spec["col"])) for r in rows if r.get(spec["col"])})
    if op == "max_val":
        return max(_num(r[spec["col"]]) for r in rows)
    if op == "min_val":
        return min(_num(r[spec["col"]]) for r in rows)
    if op == "sum_val":
        return round(sum(_num(r[spec["col"]]) for r in rows), 2)
    if op == "label_min":
        r = min(rows, key=lambda x: _num(x[spec["col"]]))
        return str(r[spec["label"]])
    if op == "label_max":
        r = max(rows, key=lambda x: _num(x[spec["col"]]))
        return str(r[spec["label"]])
    if op == "label_where":
        hits = [str(r[spec["label"]]) for r in rows if str(r.get(spec["col"])) == str(spec["val"])]
        return hits or None
    if op == "cell":
        for r in rows:
            if str(r.get(spec["key"])) == str(spec["key_val"]):
                v = str(r.get(spec["col"]))
                return _num(v) if re.fullmatch(r"-?[\d.]+", v) else v
        return None
    raise ValueError("未知 op：%s" % op)


# ---------------------------------------------------------------- 判分
_REFUSE_HINTS = ("未找到", "没有找到", "查不到", "无法", "暂无", "知识库中未", "换个问法",
                 "暂不支持", "不支持该问题", "没有相关", "未录入")


def _is_refuse(ans: str) -> bool:
    return any(h in (ans or "") for h in _REFUSE_HINTS)


def _has_num(ans: str, want: float) -> bool:
    """答案里出现这个数（整数或两位小数都算），避免被其他数字顺带命中。"""
    if want is None:
        return False
    forms = {str(int(round(want))), "%.2f" % want, "%.1f" % want}
    if abs(want - round(want)) < 1e-9:
        forms.add("%.0f" % want)
    txt = ans or ""
    for f in forms:
        if re.search(r"(?<![\d.])" + re.escape(f) + r"(?![\d])", txt):
            return True
    return False


def judge(g, ans: str) -> str:
    """hit / miss / wrong / fabricate / refuse_ok（无答案类正确拒答）。"""
    refused = _is_refuse(ans)
    if g is None:                      # 库里没有的东西：拒答才算对
        return "refuse_ok" if refused else "fabricate"
    if refused:
        return "miss"
    if isinstance(g, float):
        return "hit" if _has_num(ans, g) else "wrong"
    if isinstance(g, list):
        return "hit" if all(str(x) in ans for x in g) else "wrong"
    # 字符串型 golden（型号 / 名称 / 单元格值）
    if re.fullmatch(r"-?[\d.]+", str(g)):
        return "hit" if _has_num(ans, float(g)) else "wrong"
    return "hit" if str(g) in ans else "wrong"


# ---------------------------------------------------------------- 主流程
def run(kb: str, qs) -> dict:
    from eval_qa import get_engine          # 复用同一套引擎装配方式
    ask = get_engine(kb)
    stat = {"kb": kb, "total": 0, "hit": 0, "miss": 0, "wrong": 0, "fabricate": 0,
            "refuse_ok": 0, "answerable": 0, "noans": 0, "details": []}
    for question, spec in qs:
        g = golden(kb, spec)
        ans = ask(question)
        bucket = judge(g, ans)
        stat["total"] += 1
        if spec["op"] == "none":
            stat["noans"] += 1
        else:
            stat["answerable"] += 1
        stat[bucket] += 1
        stat["details"].append({"q": question, "op": spec["op"], "golden": g, "bucket": bucket,
                                "answer": (ans or "")[:160]})
    return stat


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", default=None, help="只跑某个 KB（valve / food）")
    ap.add_argument("--json", default=None, help="明细落盘路径（兼容旧参数）")
    ap.add_argument("--questions", default=QUESTIONS_FILE, help="题集 JSONL 路径")
    ap.add_argument("--results", default=None,
                    help="结构化结果落盘（默认 <questions 同目录>/external_results.json）")
    a = ap.parse_args()

    sets = load_questions(a.questions)
    if a.kb:
        sets = {a.kb: sets[a.kb]}

    allstat = []
    for kb, qs in sets.items():
        st = run(kb, qs)
        allstat.append(st)
        a1 = st["answerable"] or 1
        print("== %s：%d 题（可答 %d / 无答案 %d）" % (kb, st["total"], st["answerable"], st["noans"]))
        print("   命中 %d（%.1f%%）  未命中 %d  误答 %d  编造 %d  无答案正确拒答 %d/%d"
              % (st["hit"], 100.0 * st["hit"] / a1, st["miss"], st["wrong"], st["fabricate"],
                 st["refuse_ok"], st["noans"]))
        for d in st["details"]:
            if d["bucket"] in ("wrong", "fabricate"):
                print("   [%s] %s\n       golden=%s\n       答案=%s"
                      % (d["bucket"], d["q"], d["golden"], d["answer"].replace("\n", " ")[:110]))
        # 按问法类型拆开看，才知道短板在哪一类（计数 / 去重 / 极值 / 条件 / 单元格 / 无答案）
        byop = {}
        for d in st["details"]:
            byop.setdefault(d["op"], [0, 0])[0] += 1
            if d["bucket"] == "hit":
                byop[d["op"]][1] += 1
        print("   分类：" + "  ".join("%s %d/%d" % (k, v[1], v[0]) for k, v in sorted(byop.items())))

    tot = {k: sum(s[k] for s in allstat) for k in ("total", "hit", "miss", "wrong",
                                                  "fabricate", "refuse_ok", "answerable", "noans")}
    a1 = tot["answerable"] or 1
    print("\n== 合计：%d 题（可答 %d / 无答案 %d）" % (tot["total"], tot["answerable"], tot["noans"]))
    print("   规则路径命中率 %.1f%%（%d/%d）  诚实拒答 %d  误答 %d（%.1f%%）  编造 %d  无答案拒答 %d/%d"
          % (100.0 * tot["hit"] / a1, tot["hit"], tot["answerable"],
             tot["miss"], tot["wrong"], 100.0 * tot["wrong"] / a1, tot["fabricate"],
             tot["refuse_ok"], tot["noans"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(allstat, f, ensure_ascii=False, indent=2)
        print("   明细 -> %s" % a.json)

    # 结构化结果：命中/未命中/误答/编造四项分列，机器可读。
    # 口径声明写进文件，杜绝把自生成集(331题)与外部集(31题)混成一个百分比。
    results_path = a.results or os.path.join(os.path.dirname(a.questions), "external_results.json")
    payload = {
        "suite": "external-qa",
        "questions_file": os.path.basename(a.questions),
        "generated_at": __import__("datetime").datetime.now().astimezone().isoformat(),
        "metric_definition": {
            "hit": "可答题给出正确答案", "miss": "可答题诚实拒答",
            "wrong": "可答题给了错误答案", "fabricate": "无答案题却编造答案",
            "refuse_ok": "无答案题正确拒答",
        },
        "scope_note": "外部集是自证之外的补充，不与 eval_qa.py 的 331 题自生成集混算百分比；golden 由 CSV 确定性计算，不随引擎改。",
        "total": tot,
        "per_kb": {s["kb"]: {k: s[k] for k in ("total", "answerable", "noans", "hit", "miss",
                                               "wrong", "fabricate", "refuse_ok")} for s in allstat},
        "details": allstat,
    }
    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("   结构化结果 -> %s" % results_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
