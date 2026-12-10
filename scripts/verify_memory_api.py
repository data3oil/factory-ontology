#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""记忆端结构化取据接口验收探针 · 纯标准库
  M1 结构化子问题返回 hits（字段齐、iri/class 归一）
  M2 非索引库 fail-open：空结果 + stop=no_index，不抛异常
  M3 as_candidates() 能被 fusion.fuse() 直接消费且 confidence 合法
用法：python scripts/verify_memory_api.py [--only M1|M2|M3]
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


Q = "V-201 球阀的阀体材质是什么"
ENTITY = "V-201"
NS = "http://example.test/f#"


def _db():
    import evidence_kb
    tmp = tempfile.mkdtemp(prefix="ev_mem_")
    corpus = os.path.join(tmp, "corpus")
    os.makedirs(corpus, exist_ok=True)
    with open(os.path.join(corpus, "valve.md"), "w", encoding="utf-8") as f:
        f.write("# V-201 球阀\n\nV-201 型球阀的阀体材质为 CF8M，公称通径 DN50，"
                "耐压等级 PN16，适用于高压工况与常温输送管线。\n")
    with open(os.path.join(corpus, "other.md"), "w", encoding="utf-8") as f:
        f.write("# 其他\n\n本项目交付流程按周例会推进，验收前需完成自检门与留出域评测，"
                "与阀体材质选型没有直接关系。\n")
    db = os.path.join(tmp, "kb.db")
    assert evidence_kb.build(corpus, db, full=True)["segs"] >= 2
    return db


def m1():
    from evidence_kb import memory_api
    kb = {"db": _db(), "schema": {"namespace": NS, "class": "EvidenceSegment"}}
    out = memory_api.ask_subquestion(Q, ENTITY, kb)
    assert isinstance(out, dict), out
    assert out["question"] == Q and out["entity"] == ENTITY, out
    hits = out["hits"]
    assert isinstance(hits, list) and hits, out
    need = {"path", "line_from", "line_to", "heading", "snippet", "score",
            "evidence", "iri", "class"}
    assert all(need <= set(h) for h in hits), hits
    # 断值不断键：schema 给了命名空间就必须补出带前缀的 iri 与非空 class
    assert all(isinstance(h["iri"], str) and h["iri"].startswith(NS) for h in hits), hits
    assert all(h["class"] for h in hits), hits
    assert isinstance(hits[0]["evidence"], bool), hits[0]
    assert out["stats"].get("route") in ("lexical", "expand", "semantic"), out


def m2():
    from evidence_kb import memory_api
    bad = os.path.join(tempfile.mkdtemp(prefix="ev_mem_miss_"), "none.db")
    out = memory_api.ask_subquestion(Q, ENTITY, bad)
    assert out["hits"] == [], out
    assert out["stats"]["stop"] == "no_index", out
    assert "error" not in out, out


def m3():
    import fusion
    from evidence_kb import memory_api
    out = memory_api.ask_subquestion(Q, ENTITY, _db())
    cands = memory_api.as_candidates(out)
    assert isinstance(cands, list) and cands, out
    assert cands[0]["source"] == "hybrid", cands[0]
    assert cands[0]["score"] == fusion.CAND_SCORE["hybrid"], cands[0]
    r = fusion.fuse(Q, cands, kb="test")
    assert r["ok"] and r["confidence"] in ("none", "low", "medium", "high"), r
    assert "coverage" in r, r


def main():
    only = None
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1]
    groups = [("M1 结构化子问题返回 hits", m1), ("M2 无索引 fail-open", m2),
              ("M3 候选可进 fusion", m3)]
    print("=" * 66)
    print("记忆端结构化取据接口验收探针")
    print("=" * 66)
    for i, (name, fn) in enumerate(groups, 1):
        if only and only != "M%d" % i:
            continue
        check(name, fn)
    print("-" * 66)
    if FAILS:
        print("未通过 %d/%d: %s" % (len(FAILS), TOTAL[0], ", ".join(FAILS)))
        return 1
    print("全部通过 %d/%d" % (TOTAL[0], TOTAL[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
