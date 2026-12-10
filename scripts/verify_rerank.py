#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检索侧重排验收探针 · 纯标准库
  R1 开关生效（FO_RERANK=0 回原序，默认开）
  R2 不丢 evidence=True 的 hit；打分异常回落原序列
  R3 纯 coverage 档不谎报置信（rerank 不产 confidence，confidence 仍由 fusion 给）
  R4 A/B 零回归：检索级命中数不下降；判定档大候选集复用 judge_cache；时延达标
用法：python scripts/verify_rerank.py [--only R1|R2|R3|R4]
"""
import json
import os
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

TOTAL = [0]
FAILS = []
AB = {}


def check(name, fn):
    TOTAL[0] += 1
    try:
        fn()
        print("  [PASS] %s" % name)
    except Exception as e:                       # noqa: BLE001
        FAILS.append(name)
        print("  [FAIL] %s -> %r" % (name, e))
        traceback.print_exc(limit=2)


def _hits():
    return [
        {'snippet': '交付流程按周例会推进，验收前完成自检门', 'score': 0.9,
         'evidence': False, 'heading': '流程'},
        {'snippet': 'V-201 球阀的耐压等级为 PN16，阀体材质 CF8M', 'score': 0.2,
         'evidence': True, 'heading': 'V-201'},
        {'snippet': 'CF8M 属于 316 不锈钢', 'score': 0.1, 'evidence': True,
         'heading': '材质'},
    ]


def _env(key, value):
    old = os.environ.get(key)
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value
    return old


def r1_switch():
    from evidence_kb import rerank
    old = _env('FO_RERANK', '0')
    try:
        assert not rerank.enabled()
        out = rerank.rerank(_hits(), 'V-201 的耐压等级', k=3)
        assert [h['score'] for h in out] == [0.9, 0.2, 0.1], out
    finally:
        _env('FO_RERANK', old)
    os.environ['FO_RERANK'] = '1'
    try:
        assert rerank.enabled()
        out = rerank.rerank(_hits(), 'V-201 的耐压等级', k=3)
        assert [h['score'] for h in out][0] == 0.2, out  # 相关段上位
        assert all('confidence' not in h for h in out), out
    finally:
        _env('FO_RERANK', old)


def r2_evidence_keep():
    from evidence_kb import rerank
    out = rerank.rerank(_hits(), 'V-201 的耐压等级', k=2, force=True)
    assert out[0]['evidence'] is True, out  # 真证据不许被挤出 top-k
    assert out[0]['snippet'] == _hits()[1]['snippet'], out
    # snippet/score 原值不动
    assert out[0]['score'] == 0.2 and 'PN16' in out[0]['snippet'], out
    # 打分异常 → 回落原序列
    original = rerank.score_hit
    try:
        rerank.score_hit = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
        back = rerank.rerank(_hits(), 'V-201 的耐压等级', k=3, force=True)
        assert [h['score'] for h in back] == [0.9, 0.2, 0.1], back
    finally:
        rerank.score_hit = original


def r3_no_fake_confidence():
    import fusion
    from evidence_kb import rerank
    old_url = _env('EVIDENCE_JUDGE_URL', None)
    old_cloud = _env('EVIDENCE_JUDGE_CLOUD', '0')
    try:
        out = rerank.rerank(_hits(), 'V-201 的耐压等级', k=3, force=True)
        assert all('confidence' not in h for h in out), out
        assert rerank.tier_factor('V-201 的耐压等级', _hits()[1]) == 0.5, \
            '纯 coverage 档不应拿满档位加成'
        good = fusion.fuse('q', [{'answer': 'PN16', 'source': 'hybrid',
                                  'evidence': [{'value': 'PN16', 'source': 'hybrid'}]}])
        bad = fusion.fuse('q', [{'answer': 'PN16', 'source': 'hybrid',
                                 'evidence': [{'value': 'PN10', 'source': 'hybrid'}]}])
        assert good['confidence'] == 'high' and bad['confidence'] == 'low', (good, bad)
    finally:
        _env('EVIDENCE_JUDGE_URL', old_url)
        _env('EVIDENCE_JUDGE_CLOUD', old_cloud)


def _fixture_questions():
    import json
    fx = os.path.join(ROOT, 'codes', 'tests', 'fixtures', 'qa_eval')
    out = []
    for fn in sorted(os.listdir(fx)):
        if not fn.endswith('.json'):
            continue
        with open(os.path.join(fx, fn), encoding='utf-8') as f:
            data = json.load(f)
        for i, q in enumerate(data['questions']):
            if i % 8 != 0:  # 确定性抽样，控制门耗时
                continue
            out.append((data['kb'], q))
    return out


def _local_judge_cache_case():
    """local judge + 1000 hit：传 db 必须复用 judge_cache，不传则 O(n) 逐条判定。"""
    import http.server
    import sqlite3
    import threading
    import time
    from evidence_kb import decide, rerank

    state = {'calls': 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            state['calls'] += 1
            self.rfile.read(int(self.headers.get('Content-Length') or 0))
            body = json.dumps({'score': 0.7}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    old_url = _env('EVIDENCE_JUDGE_URL',
                   'http://127.0.0.1:%d/judge' % srv.server_address[1])
    old_cloud = _env('EVIDENCE_JUDGE_CLOUD', '0')
    db = sqlite3.connect(os.path.join(tempfile.mkdtemp(prefix='ev_judge_'), 'judge.db'))
    try:
        hits = [{'snippet': '候选段 %d 含判定关键词' % (i % 20),
                 'heading': 'h%d' % (i % 20), 'score': 0.5, 'evidence': False}
                for i in range(1000)]
        t0 = time.perf_counter()
        out = rerank.rerank(hits, '判定关键词', k=1000, force=True, db=db)
        elapsed = (time.perf_counter() - t0) * 1000
        assert len(out) == 1000, len(out)
        assert state['calls'] <= 20, state  # 20 个不同段，重复命中必须走缓存
        assert elapsed < 3000, elapsed
        AB['judge_cache'] = {'hits': 1000, 'judge_calls': state['calls'],
                             'ms': round(elapsed, 1)}
        # 不传 db 时的对照：逐条调 decide.score（打桩计数，避免真打 1000 次 HTTP）
        orig_avail, orig_score = decide.available, decide.score
        counted = [0]

        def fake_score(q, seg, context=None, db=None, mode=None):
            counted[0] += 1
            return 0.7, {'tier': 'local', 'degraded': False}

        try:
            decide.available = lambda: {'coverage': True, 'local': True, 'cloud': False}
            decide.score = fake_score
            rerank.rerank(hits, '判定关键词', k=1000, force=True)
        finally:
            decide.available, decide.score = orig_avail, orig_score
        assert counted[0] == len(hits), counted
        AB['judge_cache']['calls_without_db'] = counted[0]
    finally:
        db.close()
        _env('EVIDENCE_JUDGE_URL', old_url)
        _env('EVIDENCE_JUDGE_CLOUD', old_cloud)
        srv.shutdown()
        srv.server_close()


def r4_ab():
    from evidence_kb import expand, rerank
    qs = _fixture_questions()
    assert len(qs) >= 30, len(qs)
    # 检索级 A/B：用 eval_qa 题面+golden 造一个开卷证据库，比对 top-5 命中数
    corpus = tempfile.mkdtemp(prefix='ev_rerank_ab_')
    for kb, q in qs:
        if not q.get('answerable', True):
            continue
        with open(os.path.join(corpus, '%s.md' % q['id']), 'w', encoding='utf-8') as f:
            f.write('# %s\n\n问题：%s\n答案：%s\n' % (q['id'], q['question'], q['expect']))
    import evidence_kb
    db = os.path.join(tempfile.mkdtemp(prefix='ev_rerank_db_'), 'kb.db')
    evidence_kb.build(corpus, db, full=True)
    ev0 = ev1 = 0
    for kb, q in qs:
        if not q.get('answerable', True):
            continue
        base = expand.search(db, q['question'], 10)['hits']
        off = rerank.rerank(base, q['question'], k=5, force=False)
        on = rerank.rerank(base, q['question'], k=5, force=True)

        def gold_hit(rows):
            blob = ' '.join(str(h.get('snippet') or '') for h in rows)
            t = q.get('target')
            if isinstance(t, (list, tuple)):
                parts = [str(x) for x in t]
            elif t is not None:
                parts = [str(t)]
            else:
                parts = []
            if not parts:
                parts = [q['expect'].split('、')[0]]
            return all(p in blob for p in parts)

        ev0 += int(gold_hit(off))
        ev1 += int(gold_hit(on))
    AB['retrieval'] = {'n': sum(1 for _, q in qs if q.get('answerable', True)),
                       'hit_off': ev0, 'hit_on': ev1}
    assert ev1 >= ev0, (ev0, ev1)

    # 判定档大候选集：local judge + 1000 hit 必须走 judge_cache
    _local_judge_cache_case()

    # 时延：重排是纯内存打分，P95 远低于单问答的 10%（毫秒级 vs 秒级）
    import time
    bench = expand.search(db, qs[0][1]['question'], 10)['hits'] or _hits()
    lat = {}
    for state in (False, True):
        xs = []
        for _ in range(200):
            t0 = time.perf_counter()
            rerank.rerank(bench, qs[0][1]['question'], k=5, force=state)
            xs.append((time.perf_counter() - t0) * 1000)
        xs.sort()
        lat['on' if state else 'off'] = round(xs[int(len(xs) * 0.95)], 4)
    AB['p95_ms'] = lat
    # 实测 /api/ask 中位时延约 328ms（2026-12-09，TestClient），10% = 32.8ms；
    # 重排 P95 取 5ms 硬上限（占比 < 2%），远低于 10% 门槛且不受机器抖动误伤。
    assert lat['on'] < 5.0, lat


def main():
    only = None
    if "--only" in sys.argv:
        only = sys.argv[sys.argv.index('--only') + 1]
    groups = [("R1 开关生效", r1_switch), ("R2 证据不丢/异常回落", r2_evidence_keep),
              ("R3 不谎报置信", r3_no_fake_confidence), ("R4 A/B 零回归", r4_ab)]
    print("=" * 66)
    print("检索侧重排验收探针")
    print("=" * 66)
    for i, (name, fn) in enumerate(groups, 1):
        if only and only != "R%d" % i:
            continue
        check(name, fn)
    print("-" * 66)
    if AB:
        print("A/B 数字: %s" % AB)
    if FAILS:
        print("未通过 %d/%d: %s" % (len(FAILS), TOTAL[0], ", ".join(FAILS)))
        return 1
    print("全部通过 %d/%d" % (TOTAL[0], TOTAL[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
