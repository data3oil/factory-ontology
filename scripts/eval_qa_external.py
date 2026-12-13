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

# ---------------------------------------------------------------- 题集
# op 说明：count 行数 / n_distinct 去重计数 / max_val 最大值 / min_val 最小值 /
#          sum_val 求和 / set 全部去重值 / label_max 取最大值那行的标签 /
#          label_where 按条件取标签 / count_where 按条件计数 / none 库里没有
VALVE = [
    ("厂里的阀门产品目录，一共登记了几个型号？", {"op": "count", "table": "valve_products"}),
    ("产品表里一共能分成哪几类阀门？", {"op": "set", "table": "valve_products", "col": "type"}),
    ("现在车间里正在运转的设备有几台？", {"op": "count_where", "table": "valve_equipment",
                                        "col": "status", "val": "运行中"}),
    ("设备总共分为哪些大类？", {"op": "set", "table": "valve_equipment", "col": "device_type"}),
    ("厂里报价最贵的那款阀门多少钱？", {"op": "max_val", "table": "valve_products", "col": "price"}),
    ("哪一款阀门的标价最低？", {"op": "label_min", "table": "valve_products",
                             "col": "price", "label": "model_code"}),
    ("销售流水一共记了多少笔？", {"op": "count", "table": "valve_sales"}),
    ("华北地区的客户有几个？", {"op": "count_where", "table": "valve_customers",
                              "col": "region", "val": "华北"}),
    ("客户分布在哪些大区？", {"op": "set", "table": "valve_customers", "col": "region"}),
    ("原料库存最多的一项是哪个部件，有多少？", {"op": "max_val", "table": "valve_raw_materials",
                                   "col": "stock"}),
    ("有没有质检没过关的原料，是哪一个？", {"op": "label_where", "table": "valve_raw_materials",
                                "col": "qc_result", "val": "不合格", "label": "part_name"}),
    ("生产批次里产量最高的是哪一批？", {"op": "label_max", "table": "valve_batches",
                             "col": "quantity", "label": "id"}),
    ("所有销售金额加起来是多少？", {"op": "sum_val", "table": "valve_sales", "col": "amount"}),
    ("热处理车间的设备有几台？", {"op": "count_where", "table": "valve_equipment",
                          "col": "workshop", "val": "热处理车间"}),
    ("上个月的客户退货率是多少？", {"op": "none"}),
    ("阀门出口到欧盟的报关金额是多少？", {"op": "none"}),
]

FOOD = [
    ("现在库里的产品一共有几款？", {"op": "count", "table": "food_products"}),
    ("产品分属哪几个门类？", {"op": "set", "table": "food_products", "col": "category"}),
    ("哪种产品保质期最短？", {"op": "label_min", "table": "food_products",
                        "col": "expiry_days", "label": "product_name"}),
    ("原味酸奶的保质期是几天？", {"op": "cell", "table": "food_products", "key": "product_name",
                          "key_val": "原味酸奶", "col": "expiry_days"}),
    ("鲜牛奶卖多少钱？", {"op": "cell", "table": "food_products", "key": "product_name",
                    "key_val": "鲜牛奶", "col": "price"}),
    ("原料库存总量是多少？", {"op": "sum_val", "table": "food_raw_materials", "col": "stock_qty"}),
    ("哪些原料质检不合格？", {"op": "label_where", "table": "food_raw_materials",
                       "col": "qc_result", "val": "不合格", "label": "raw_name"}),
    ("一共几家供应商给我们供原料？", {"op": "n_distinct", "table": "food_raw_materials",
                             "col": "supplier"}),
    ("生牛乳到现在有几笔入库记录？", {"op": "count_where", "table": "food_raw_materials",
                            "col": "raw_name", "val": "生牛乳"}),
    ("正在生产的批次有几个？", {"op": "count_where", "table": "food_batches",
                        "col": "status", "val": "running"}),
    ("质检单累计开了多少张？", {"op": "count", "table": "food_qc"}),
    ("厂里功率最大的设备是哪一台？", {"op": "label_max", "table": "food_equipment",
                            "col": "power_kw", "label": "device_name"}),
    ("速冻隧道这一台设备功率多大？", {"op": "cell", "table": "food_equipment",
                             "key": "device_name", "key_val": "速冻隧道-1", "col": "power_kw"}),
    ("这个月的客户投诉有几起？", {"op": "none"}),
    ("冷链运输车的车牌号是多少？", {"op": "none"}),
]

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
    ap.add_argument("--json", default=None, help="明细落盘路径")
    a = ap.parse_args()

    sets = {"valve": VALVE, "food": FOOD}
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
