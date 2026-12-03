#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本体语义桥验收探针 · 纯标准库

验 codes/evidence_kb/ontology_bridge.py 与它接进扩展环后的效果：
  B1 同义词组展开：CF8M 能带出同组的 316
  B2 接进 expand：没有词面重叠的 316 文档能被召回
  B3 不污染：问题词与无关词不会被塞进扩展集

用法：python scripts/verify_ontology_bridge.py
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


def _corpus():
    tmp = tempfile.mkdtemp(prefix="ev_bridge_")
    docs = {
        "a_valve.md": "# V-201 球阀\n\nV-201 型球阀的密封面采用 CF8M，公称通径 DN50。\n",
        "b_alt.md": "# 不锈钢说明\n\n316 不锈钢的耐压等级为 PN16，适用温度 -20~180 摄氏度。\n",
        "c_noise.md": "# 交付流程\n\n本项目按周例会推进，验收前需完成自检门与留出域评测。\n",
    }
    for fn, body in docs.items():
        with open(os.path.join(tmp, fn), "w", encoding="utf-8") as f:
            f.write(body)
    return tmp


def _db():
    import evidence_kb
    tmp = tempfile.mkdtemp(prefix="ev_bridge_db_")
    db = os.path.join(tmp, "kb.db")
    evidence_kb.build(_corpus(), db, full=True, only=None)
    return db


Q = "V-201 密封面采用什么材质"


def b1_alias():
    from evidence_kb import ontology_bridge as ob
    br = ob.load()
    got = ob.expand("V-201 型球阀的密封面采用 CF8M", set(), br)
    terms = [x["term"] if isinstance(x, dict) else x for x in got]
    assert any(t in ("316", "cf8m") for t in terms), terms
    assert all(t != "v-201" for t in terms), terms


def b2_recall():
    import evidence_kb
    from evidence_kb import expand, ontology_bridge as ob
    db = _db()
    br = ob.load()
    base = expand.search(db, Q, 5, rounds=1)
    withb = expand.search(db, Q, 5, rounds=1, ontology=br)
    p0 = [h["path"] for h in base["hits"]]
    p1 = [h["path"] for h in withb["hits"]]
    assert "b_alt.md" not in p0, "不带本体时不应召回 316 文档（语料构造失效）：%s" % p0
    assert "b_alt.md" in p1[:3], "接本体后 316 文档应进前三：%s" % p1
    assert withb["stats"].get("ontology_terms"), "stats.ontology_terms 必须记录本体带出的词"


def b3_no_pollution():
    from evidence_kb import ontology_bridge as ob
    br = ob.load()
    got = ob.expand("V-201 密封面采用 CF8M", {"密封", "材质", "什么"}, br)
    terms = [x["term"] if isinstance(x, dict) else x for x in got]
    for bad in ("密封", "材质", "什么"):
        assert bad not in terms, "问题词被本体桥塞回扩展集：%s" % terms
    assert "周例会" not in terms


def b4_hypernym():
    from evidence_kb import ontology_bridge as ob
    d = tempfile.mkdtemp(prefix="ev_nt_")
    nt = os.path.join(d, "mini.nt")
    with open(nt, "w", encoding="utf-8") as f:
        f.write('<http://ex.com#ballvalve> <http://www.w3.org/2000/01/rdf-schema#subClassOf> '
                '<http://ex.com#valve> .\n')
    br = ob.load(nt_file=nt)
    got = ob.expand("ballvalve seal face uses CF8M", set(), br)
    terms = [x["term"] for x in got if isinstance(x, dict)]
    assert "valve" in terms, "上下位桥没把父类词带出来：%s" % terms


def main():
    print("=" * 66)
    print("本体语义桥验收探针")
    print("=" * 66)
    for name, fn in [("B1 同义词组展开", b1_alias),
                     ("B2 接进扩展环召回", b2_recall),
                     ("B3 不污染扩展集", b3_no_pollution),
                     ("B4 上下位桥", b4_hypernym)]:
        check(name, fn)
    print("-" * 66)
    if FAILS:
        print("未通过 %d/%d: %s" % (len(FAILS), TOTAL[0], ", ".join(FAILS)))
        return 1
    print("全部通过 %d/%d" % (TOTAL[0], TOTAL[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
