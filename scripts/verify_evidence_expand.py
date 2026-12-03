#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据层扩展环（O-SAG2）验收探针 · 纯标准库

只验行为，不验实现。目标模块：
  codes/evidence_kb/expand.py   — 查询期「段落→词项→新段落」扩展环
  codes/evidence_kb/decide.py   — 三档证据判定（覆盖率 / 本地 / 云端）
  codes/evidence_kb/router.py   — 检索路由（精确 / 扩展 / 语义）

用法：python scripts/verify_evidence_expand.py [--only P1|P2|P3|P4|P5|D1|D2|R1]
不带 --only 全跑。退出码 0 = 全绿。

语料是构造的：三个文档构成一条二跳链，第四份是干扰项。
  docA  V-201 球阀的阀体材质为 CF8M
  docB  CF8M 属于 316 不锈钢，耐压等级 PN16
  docC  CF8 属于 304 不锈钢，耐压等级 PN10（干扰，别被当成答案）
问题「V-201 型球阀能承受多大压力」首跳只能到 docA，压力事实在 docB，
必须靠 CF8M 这个词桥过去。这正是 SAG2 的机制要解决的问题。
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


def _corpus(tmp):
    os.makedirs(tmp, exist_ok=True)
    docs = {
        "a_valve.md": "# V-201 球阀\n\nV-201 型球阀的阀体材质为 CF8M，公称通径 DN50。\n",
        "b_material.md": "# 材质手册\n\nCF8M 属于 316 不锈钢，耐压等级为 PN16，适用温度 -20~180 摄氏度。\n",
        "c_distractor.md": "# 其他材质\n\nCF8 属于 304 不锈钢，耐压等级为 PN10，适用于低压工况。\n",
        "d_unrelated.md": "# 交付流程\n\n本项目按周例会推进，验收前需完成自检门与留出域评测。\n",
    }
    for fn, body in docs.items():
        with open(os.path.join(tmp, fn), "w", encoding="utf-8") as f:
            f.write(body)
    return tmp


def _build(db):
    import evidence_kb
    tmp = tempfile.mkdtemp(prefix="ev_expand_")
    corpus = _corpus(tmp)
    stat = evidence_kb.build(corpus, db, full=True, only=None)
    assert stat["segs"] >= 4, stat
    return stat


def _fresh_db():
    d = tempfile.mkdtemp(prefix="ev_db_")
    db = os.path.join(d, "kb.db")
    _build(db)
    return db


Q = "V-201 型球阀能承受多大压力"


def _hits(res):
    assert isinstance(res, dict), res
    hits = res.get("hits")
    assert isinstance(hits, list), "expand.search 必须返回 hits 列表"
    return hits


def _paths(hits):
    return [h.get("path") for h in hits]


# ── P1 机制：必须靠扩展才能拿到第二跳 ────────────────────────────────
def p1_multihop():
    import evidence_kb
    from evidence_kb import expand
    db = _fresh_db()
    base = evidence_kb.search(db, Q, 5)
    res = expand.search(db, Q, 10)
    hits = _hits(res) if isinstance(res, dict) else res
    paths = _paths(hits)
    assert "b_material.md" not in _paths(base), \
        "基线已经召回第二跳，语料构造失效：%s" % _paths(base)
    assert "b_material.md" in paths[:3], "扩展环没把第二跳带进前三：%s" % paths
    st = res.get("stats") or {}
    assert st.get("rounds", 0) >= 1, "stats.rounds 必须是实际扩展轮数：%r" % st
    assert st.get("judgments", 0) >= 1, "必须记录判定次数：%r" % st


# ── P2 问题词不进扩展集 ────────────────────────────────────────────
def p2_no_question_terms():
    from evidence_kb import expand
    db = _fresh_db()
    res = expand.search(db, Q, 10)
    st = res.get("stats") or {}
    act = st.get("activated") or []
    assert act, "stats.activated 不能为空（否则无法审计扩展词）"
    import re
    cjk = re.compile(r"[\u4e00-\u9fff]+")
    q_runs = cjk.findall(Q)
    q_grams = set()
    for run in q_runs:
        q_grams.add(run)
        q_grams.update(run[i:i + 2] for i in range(len(run) - 1))
    bad = [t for t in act if t in q_grams]
    assert not bad, "扩展词里混进了问题词/bigram：%s" % bad


# ── P3 每词单查 + 交错合并（不是拼一条查询）────────────────────────
def p3_per_term_lists():
    from evidence_kb import expand
    db = _fresh_db()
    res = expand.search(db, Q, 10)
    st = res.get("stats") or {}
    assert st.get("term_lists", 0) >= 2, \
        "必须按词分别检索（stats.term_lists>=2），实际 %r" % st.get("term_lists")
    assert st.get("interleaved") is True, "候选必须交错合并，stats.interleaved 应为 True"


# ── P4 预算硬闸 ───────────────────────────────────────────────────
def p4_budget():
    from evidence_kb import expand
    db = _fresh_db()
    res = expand.search(db, Q, 10, budget=1)
    st = res.get("stats") or {}
    assert st.get("judgments", 0) <= 2, "budget=1 时判定次数必须 <=2（含一次收尾），实际 %r" % st
    assert st.get("stop") in ("budget", "no_new", "no_terms", "done"), st
    _hits(res)


# ── P5 判定器失败：降级但不阻塞、不静默 ────────────────────────────
def p5_judge_failure():
    from evidence_kb import expand
    db = _fresh_db()

    def boom(*a, **k):
        raise RuntimeError("judge down")

    res = expand.search(db, Q, 10, judge=boom)
    st = res.get("stats") or {}
    assert st.get("degraded") is True, "判定器异常必须置 degraded=true，实际 %r" % st
    assert _hits(res), "判定器挂了仍要返回候选（fail-open），不能返回空"


# ── P0 无索引：结构化返回，不抛异常 ────────────────────────────────
def p0_no_index():
    from evidence_kb import expand
    res = expand.search(os.path.join(tempfile.mkdtemp(), "nope.db"), Q, 5)
    assert res.get("hits") == [], res
    assert (res.get("stats") or {}).get("stop") == "no_index", res


# ── P6 去重与同文件多样性 ─────────────────────────────────────────
def p6_dedup_diversity():
    from evidence_kb import expand
    db = _fresh_db()
    res = expand.search(db, Q, 10)
    hits = _hits(res)
    keys = [(h.get("path"), h.get("line_from")) for h in hits]
    assert len(keys) == len(set(keys)), "结果有重复段：%s" % keys
    per = {}
    for h in hits:
        per[h.get("path")] = per.get(h.get("path"), 0) + 1
    assert all(v <= 2 for v in per.values()), "同一文件最多 2 段，实际 %s" % per


# ── D1 判定器：相关 > 不相关，且有 tier 标记 ──────────────────────
def d1_coverage_order():
    from evidence_kb import decide
    rel = {"path": "b_material.md", "heading": "材质手册",
           "body": "CF8M 属于 316 不锈钢，耐压等级为 PN16。"}
    irr = {"path": "d.md", "heading": "交付流程",
           "body": "本项目按周例会推进，验收前需完成自检门。"}
    s1, m1 = decide.score("CF8M 的耐压等级是多少", rel)
    s2, m2 = decide.score("CF8M 的耐压等级是多少", irr)
    assert 0.0 <= s1 <= 1.0 and 0.0 <= s2 <= 1.0, (s1, s2)
    assert s1 > s2 + 0.15, "相关段必须明显高于无关段：%r vs %r" % (s1, s2)
    assert (m1 or {}).get("tier") in ("coverage", "local", "cloud"), m1


# ── D2 判定器永不抛异常 ───────────────────────────────────────────
def d2_never_raises():
    from evidence_kb import decide
    for args in [(None, None), ("", {}), ("问题", {"body": None}), ("问题", None)]:
        s, m = decide.score(*args)
        assert isinstance(s, float) and 0.0 <= s <= 1.0, (args, s, m)
        assert isinstance(m, dict), (args, m)


# ── R1 路由 ───────────────────────────────────────────────────────
def r1_router():
    from evidence_kb import router as R
    cases = [
        ("V-201 的材质", "lexical"),
        ("V-201 的材质所属的牌号对应哪个耐压等级", "expand"),
        ("我们为什么要做自检门", "expand"),
    ]
    for q, want in cases:
        got = R.route(q)
        assert isinstance(got, dict) and got.get("mode") == want, (q, got)
        assert got.get("reason"), (q, got)


def main():
    only = None
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index("--only") + 1]
    groups = {
        "P0": [("P0 无索引返回", p0_no_index)],
        "P1": [("P1 二跳扩展召回", p1_multihop)],
        "P2": [("P2 问题词排除", p2_no_question_terms)],
        "P3": [("P3 每词单查交错", p3_per_term_lists)],
        "P4": [("P4 预算硬闸", p4_budget)],
        "P5": [("P5 判定器降级", p5_judge_failure)],
        "P6": [("P6 去重与多样性", p6_dedup_diversity)],
        "D1": [("D1 相关>无关", d1_coverage_order)],
        "D2": [("D2 判定器不抛异常", d2_never_raises)],
        "R1": [("R1 路由三态", r1_router)],
    }
    order = ["P0", "P1", "P2", "P3", "P4", "P5", "P6", "D1", "D2", "R1"]
    print("=" * 66)
    print("证据层扩展环验收探针")
    print("=" * 66)
    for g in order:
        if only and g != only:
            continue
        for name, fn in groups[g]:
            check(name, fn)
    print("-" * 66)
    if FAILS:
        print("未通过 %d/%d: %s" % (len(FAILS), TOTAL[0], ", ".join(FAILS)))
        return 1
    print("全部通过 %d/%d" % (TOTAL[0], TOTAL[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
