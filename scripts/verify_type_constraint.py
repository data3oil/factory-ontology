#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本体桥「类型约束」验收探针 · 纯标准库

验两件事（P3 剩余项之一）：
  B5 实例表面变体命中：NT 里的 <...#v_201> 能在正文 "V-201" 上命中
  B6 类型约束：扩展词带类（cls）时，候选段必须含该类实例，否则被挡
  B7 无 NT 时不误伤：桥里没有类信息（旧库/无 NT）时行为与改造前一致

用法：python scripts/verify_type_constraint.py
"""
import os
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))

TOTAL = [0]
FAILS = []


def check(name, fn):
    TOTAL[0] += 1
    try:
        fn()
        print("  [PASS] %s" % name)
    except Exception as e:                       # noqa: BLE001
        FAILS.append(name)
        print("  [FAIL] %s -> %r" % (name, e))
        traceback.print_exc(limit=2)


NT = """\
<http://ex.com#v_201> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://ex.com#ballvalve> .
<http://ex.com#v_205> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://ex.com#ballvalve> .
<http://ex.com#p_900> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://ex.com#pump> .
<http://ex.com#ballvalve> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <http://ex.com#valve> .
"""

DOCS = {
    "a_seed.md": "# V-201 球阀\n\nV-201 球阀的密封面采用 PTFE，公称通径 DN50。\n",
    "b_sibling.md": "# V-205 球阀\n\nV-205 球阀的密封面采用 CF8M，耐压 PN16。\n",
    "c_generic.md": "# ballvalve 选型\n\nballvalve 通用选型按压力等级与温度区间确定，不涉及具体型号。\n",
    "d_pump.md": "# P-900 泵\n\nP-900 泵的轴承温度上限为 80 摄氏度。\n",
}

Q = "V-201 球阀密封面采用什么材质"


def _nt():
    d = tempfile.mkdtemp(prefix="ev_nt_cls_")
    p = os.path.join(d, "cls.nt")
    with open(p, "w", encoding="utf-8") as f:
        f.write(NT)
    return p


def _db():
    import evidence_kb
    tmp = tempfile.mkdtemp(prefix="ev_cls_corpus_")
    for fn, body in DOCS.items():
        with open(os.path.join(tmp, fn), "w", encoding="utf-8") as f:
            f.write(body)
    db = os.path.join(tmp, "kb.db")
    evidence_kb.build(tmp, db, full=True, only=None)
    return db


def b5_surface_variant():
    """NT 的 v_201 要能在正文 V-201 上命中（下划线/连字符/去分隔三种写法）。"""
    from evidence_kb import ontology_bridge as ob
    br = ob.load(nt_file=_nt())
    assert br["sources"].get("nt_file"), br["sources"]
    inst = br.get("instances") or {}
    assert "ballvalve" in inst, "NT 的 rdf:type 没建成 类->实例 表：%s" % list(inst)
    assert "v 201" in inst["ballvalve"] or "v_201" in str(inst["ballvalve"]), inst
    # 正文 "V-201 球阀的密封面采用 PTFE" 必须被认成 ballvalve 的实例
    assert ob.mentions_instance("V-201 球阀的密封面采用 PTFE", "ballvalve", br), \
        "实例表面变体没命中正文 V-201"


def b6_type_constraint():
    """带 cls 的扩展词按实例取候选：召回 V-205 段，挡掉无实例的泛论段。"""
    import evidence_kb
    from evidence_kb import expand, ontology_bridge as ob
    db = _db()
    br = ob.load(nt_file=_nt())
    items = ob.expand("V-201 球阀的密封面采用 PTFE", set(), br)
    tagged = [x for x in items if isinstance(x, dict) and x.get("cls")]
    assert tagged, "扩展词没带类型约束（cls）：%s" % items

    res = expand.search(db, Q, 5, rounds=1, ontology=br)
    paths = [h["path"] for h in res["hits"]]
    assert "b_sibling.md" in paths, "同类实例段 V-205 没被召回：%s" % paths
    assert "c_generic.md" not in paths, \
        "无 ballvalve 实例的泛论段没被类型约束挡掉：%s" % paths
    assert res["stats"].get("type_filtered", 0) >= 1, \
        "stats 没记类型约束挡掉的条数：%s" % res["stats"]


def b7_no_nt_no_change():
    """无 NT（没有类信息）时不加约束，行为与改造前一致。"""
    from evidence_kb import ontology_bridge as ob
    br = ob.load(nt_file=None)
    items = ob.expand("V-201 球阀的密封面采用 PTFE", set(), br)
    assert not [x for x in items if isinstance(x, dict) and x.get("cls")], \
        "无 NT 时不该有 cls：%s" % items


def main():
    print("=" * 66)
    print("本体桥类型约束验收探针")
    print("=" * 66)
    for name, fn in [("B5 实例表面变体命中", b5_surface_variant),
                     ("B6 类型约束过滤", b6_type_constraint),
                     ("B7 无 NT 不误伤", b7_no_nt_no_change)]:
        check(name, fn)
    print("-" * 66)
    if FAILS:
        print("未通过 %d/%d: %s" % (len(FAILS), TOTAL[0], ", ".join(FAILS)))
        return 1
    print("全部通过 %d/%d" % (TOTAL[0], TOTAL[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
