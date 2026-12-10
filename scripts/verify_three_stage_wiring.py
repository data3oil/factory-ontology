#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三段协议接线验收门 · 纯标准库（P1-1）

场景：FO_THREE_STAGE=1，注册 KB 没有自己的 <kb>.db，只有 default.db；
问题锁定本体实例且确定性引擎未命中。门必须观察到：
  1. fusion.fuse() 真的被调用且候选数 > 0；
  2. 至少一条三段候选（answer 含哨兵）的 engines 含 'hybrid'；
  3. 记忆端 stats 明示实际回退到的库名，不许静默 no_index。

用法：python scripts/verify_three_stage_wiring.py
"""
import os
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))

SENTINEL = "三段接线哨兵TSW001"
QUESTION = "P999 的库存是多少"   # 数据查询、确定性引擎未命中、非跨域，且不污染 KB 词表
KB = "food"
ENTITY = "p999"

FAILS = []


def check(name, fn):
    try:
        fn()
        print("  [PASS] %s" % name)
    except Exception as e:                       # noqa: BLE001
        FAILS.append(name)
        print("  [FAIL] %s -> %r" % (name, e))
        traceback.print_exc(limit=3)


def _env_set(key, value):
    old = os.environ.get(key)
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value
    return old


def _fixture():
    import evidence_kb
    tmp = tempfile.mkdtemp(prefix="ts_wiring_")
    corpus = os.path.join(tmp, "corpus")
    os.makedirs(corpus, exist_ok=True)
    with open(os.path.join(corpus, "p999.md"), "w", encoding="utf-8") as f:
        f.write("# P999 库存\n\nP999 的库存数量为 128 件，%s，存放于四号库。\n"
                % SENTINEL)
    db = os.path.join(tmp, "default.db")
    assert evidence_kb.build(corpus, db, full=True)["segs"] >= 1
    nt = os.path.join(tmp, "tiny.nt")
    with open(nt, "w", encoding="utf-8") as f:
        f.write("<http://ex.test#p999> "
                "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type> "
                "<http://ex.test#Product> .\n")
    return tmp, db, nt


def test_fusion_got_three_stage_candidate():
    tmp, db, nt = _fixture()
    saved = {
        k: _env_set(k, v) for k, v in {
            "EVIDENCE_KB_HOME": tmp,
            "EVIDENCE_ONTOLOGY_NT": nt,
            "FO_THREE_STAGE": "1",
            "FO_RERANK": "1",
            "FO_EVIDENCE_FULL": "0",
            "EVIDENCE_JUDGE_URL": None,
            "EVIDENCE_JUDGE_CLOUD": "0",
        }.items()
    }
    try:
        import api_server as api
        import fusion
        from evidence_kb import memory_api
        calls = []
        original = fusion.fuse

        def spy(q, candidates, **kwargs):
            calls.append([{"answer": str(c.get("answer") or ""),
                           "source": c.get("source"),
                           "engines": list(c.get("engines") or [])}
                          for c in (candidates or [])])
            return original(q, candidates, **kwargs)

        api.fusion.fuse = spy
        try:
            out = api._ask_impl(api.AskReq(question=QUESTION, kb=KB))
        finally:
            api.fusion.fuse = original
        assert calls, "fusion.fuse() 从未被调用：%s" % out
        assert any(len(cands) > 0 for cands in calls), calls
        hit = [c for cands in calls for c in cands
               if SENTINEL in c["answer"] and "hybrid" in c["engines"]]
        assert hit, "没有任何三段候选（哨兵+hybrid）进入 fusion：%s" % calls

        mem = memory_api.ask_subquestion(QUESTION, ENTITY, KB)
        stats = mem.get("stats") or {}
        assert stats.get("db") == "default.db", stats
        assert stats.get("fallback_from") == "%s.db" % KB, stats
        assert mem.get("hits"), mem
    finally:
        for k, v in saved.items():
            _env_set(k, v)


def main():
    print("=" * 66)
    print("三段协议接线验收门（候选必须进 fusion）")
    print("=" * 66)
    check("三段候选进 fusion.fuse() 且 stats 明示回退库",
          test_fusion_got_three_stage_candidate)
    print("-" * 66)
    if FAILS:
        print("未通过 %d/1: %s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("全部通过 1/1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
