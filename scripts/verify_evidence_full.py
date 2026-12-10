#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""原文证据可回溯验收探针 · 纯标准库
  F1 默认不返回 full_text；with_full=True 逐字等于库中段落 body
  F2 as_candidates 把 full_text 放进 quote，fusion._coverage 认 quote
  F3 FO_EVIDENCE_FULL 开关默认关、置 1 时默认带全文
用法：python scripts/verify_evidence_full.py [--only F1|F2|F3]
"""
import os
import sqlite3
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))

TOTAL = [0]
FAILS = []
BODY = ("# V-201 球阀验收\n\nV-201 型球阀共 16 个批次完成耐压复检，"
        "阀体材质为 CF8M，耐压等级 PN16，适用于高压常温输送管线。\n")
Q = "V-201 的耐压等级与复检批次"
ENTITY = "V-201"


def check(name, fn):
    TOTAL[0] += 1
    try:
        fn()
        print("  [PASS] %s" % name)
    except Exception as e:                       # noqa: BLE001
        FAILS.append(name)
        print("  [FAIL] %s -> %r" % (name, e))
        traceback.print_exc(limit=2)


def _db():
    import evidence_kb
    tmp = tempfile.mkdtemp(prefix='ev_full_')
    corpus = os.path.join(tmp, 'corpus')
    os.makedirs(corpus, exist_ok=True)
    with open(os.path.join(corpus, 'valve.md'), 'w', encoding='utf-8') as f:
        f.write(BODY)
    db = os.path.join(tmp, 'kb.db')
    assert evidence_kb.build(corpus, db, full=True)['segs'] >= 1
    return db


def _body_at(db, path, lf):
    """按命中段（path + line_from）取 body，不能拿首段当期望值。"""
    c = sqlite3.connect(db)
    rows = c.execute('SELECT body FROM segs WHERE path=? AND lf=? LIMIT 1',
                     (path, lf)).fetchone()
    c.close()
    return rows[0] if rows else ''


def _env(key, value):
    old = os.environ.get(key)
    os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)
    return old


def f1_default_off():
    from evidence_kb import memory_api
    db = _db()
    old = _env('FO_EVIDENCE_FULL', None)
    try:
        out = memory_api.ask_subquestion(Q, ENTITY, db)
        assert out['hits'] and all('full_text' not in h for h in out['hits']), out
        out2 = memory_api.ask_subquestion(Q, ENTITY, db, with_full=True)
        assert out2['hits'], out2
        h = out2['hits'][0]
        expected = _body_at(db, h['path'], h['line_from'])
        assert h['full_text'] == expected, (h['full_text'], expected)
        assert h['char_span'] == [h['line_from'], h['line_to']], h
    finally:
        _env('FO_EVIDENCE_FULL', old)


def f2_quote_coverage():
    import fusion
    from evidence_kb import memory_api
    db = _db()
    old = _env('FO_EVIDENCE_FULL', None)
    try:
        out = memory_api.ask_subquestion(Q, ENTITY, db, with_full=True)
        cands = memory_api.as_candidates(out)
        assert cands and cands[0]['evidence'][0].get('quote'), cands
        # 固定答案文本为单一数字，隔离 quote 对 coverage 的贡献
        cands[0]['answer'] = '共 16 个批次'
        with_q = fusion.fuse('共 16 个批次', cands, kb='test')
        bare = [dict(c) for c in cands]
        bare[0]['evidence'] = [{k: v for k, v in cands[0]['evidence'][0].items()
                                if k != 'quote'} | {'value': '批次记录'}]
        without_q = fusion.fuse('共 16 个批次', bare, kb='test')
        assert with_q['coverage'] == 1.0, with_q
        assert without_q['coverage'] == 0.0, without_q
        assert with_q['coverage'] > without_q['coverage']
    finally:
        _env('FO_EVIDENCE_FULL', old)


def f3_env_switch():
    from evidence_kb import memory_api
    db = _db()
    old = _env('FO_EVIDENCE_FULL', None)
    try:
        assert not memory_api.want_full()
        assert all('full_text' not in h
                   for h in memory_api.ask_subquestion(Q, ENTITY, db)['hits'])
        os.environ['FO_EVIDENCE_FULL'] = '1'
        assert memory_api.want_full()
        assert all('full_text' in h
                   for h in memory_api.ask_subquestion(Q, ENTITY, db)['hits'])
    finally:
        _env('FO_EVIDENCE_FULL', old)


def main():
    only = None
    if '--only' in sys.argv:
        only = sys.argv[sys.argv.index('--only') + 1]
    groups = [("F1 全文默认关/逐字回填", f1_default_off),
              ("F2 quote 进 fusion coverage", f2_quote_coverage),
              ("F3 FO_EVIDENCE_FULL 开关", f3_env_switch)]
    print("=" * 66)
    print("原文证据可回溯验收探针")
    print("=" * 66)
    for i, (name, fn) in enumerate(groups, 1):
        if only and only != 'F%d' % i:
            continue
        check(name, fn)
    print('-' * 66)
    if FAILS:
        print("未通过 %d/%d: %s" % (len(FAILS), TOTAL[0], ', '.join(FAILS)))
        return 1
    print("全部通过 %d/%d" % (TOTAL[0], TOTAL[0]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
