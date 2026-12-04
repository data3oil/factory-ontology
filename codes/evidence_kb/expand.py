# -*- coding: utf-8 -*-
"""查询期「段落→词项→新段落」扩展环（SAG2 机制的本体化移植）。

机制：
  第 0 轮用 BM25 召回候选段并判定打分；从高分段（seed）里抽词项（激活），
  每个激活词单独检索一批新段，按激活分交错（round-robin）并入候选池，
  再对新候选判定；多轮迭代，最后把「扩展优先级 act」按 ACT_WEIGHT 计入最终排序分，
  使二跳段（问题词不直接命中、但被高分段的词项带出来）能进前列。

参数含义（DEFAULTS）：
  candidates 第 0 轮 BM25 进池条数；seeds 每轮取多少个高分段做种子；
  terms 每轮激活词上限；rounds 扩展轮数（不含第 0 轮）；
  budget 判定次数总预算；top_k 默认返回条数。

失败一律降级记账：单条判定异常 → degraded=True、该条记 0.0、meta 记 degraded，
不阻塞检索；db 不存在 → stop='no_index' 空结果。
"""
import argparse
import json
import math
import os
import re
import sqlite3
import time

import sys

from . import decide, retrieval

DEFAULTS = {'candidates': 40, 'seeds': 5, 'terms': 12, 'rounds': 2,
            'budget': 60, 'top_k': 10}
ACT_WEIGHT = 0.3
PER_TERM_LIMIT = 20
NEW_PER_ROUND = 100

CJK_RUN = re.compile("[\u4e00-\u9fff]+")
EVIDENCE_MIN = 0.45


def _connect(db):
    return sqlite3.connect(db)


def _ensure_vocab(c):
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts5vocab_exp "
              "USING fts5vocab('segs_fts','row')")


def _df(c, term):
    # 优先读建库时落盘的 term_df；旧库回退 fts5vocab（逐词查，慢但不报错）。
    try:
        row = c.execute("SELECT df FROM term_df WHERE term=?", (term,)).fetchone()
        if row is not None:
            return int(row[0])
    except sqlite3.Error:
        pass
    row = c.execute("SELECT doc FROM fts5vocab_exp WHERE term=?", (term,)).fetchone()
    return int(row[0]) if row else 0


def _idf(df, N):
    if df <= 0:
        return 0.0
    return math.log(1 + (N - df + 0.5) / (df + 0.5))


def _seg_row(row):
    return {'id': row[0], 'path': row[1], 'lf': row[2], 'lt': row[3],
            'heading': row[4], 'body': row[5], 'chars': row[6]}


def _judge_one(judge, q, seg, context):
    fn = judge if judge is not None else decide.score
    r = fn(q, seg, context)
    if isinstance(r, tuple):
        return float(r[0])
    return float(r)


def _question_terms(q):
    qs = retrieval.terms_of(q)
    out = set(qs)
    for t in qs:
        if CJK_RUN.fullmatch(t) and len(t) >= 2:
            for i in range(len(t) - 1):
                out.add(t[i:i + 2])
    return out


def _clean_jsonable(x):
    if isinstance(x, dict):
        return {str(k): _clean_jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean_jsonable(v) for v in x]
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def _match_expr(qs):
    if not qs:
        return '""'
    joiner = " AND " if len(qs) <= 2 else " OR "
    return joiner.join('"%s"' % t for t in qs)


def _context_of(pool, topn):
    ranked = sorted(pool.values(), key=lambda it: -(it.get('judged') or 0.0))
    parts = []
    for it in ranked[:topn]:
        parts.append((it['seg'].get('body') or '')[:300])
    return "\n".join(parts)


def _judge_item(item, q, context, budget_left, stats, judge=None):
    """判一条；返回是否消耗了预算。异常降级记账。"""
    if budget_left <= 0:
        return False
    seg = {'path': item['seg'].get('path', ''),
           'heading': item['seg'].get('heading', ''),
           'body': item['seg'].get('body', '')}
    try:
        s = _judge_one(judge, q, seg, context)
        item['judged'] = s
        item['meta'] = None
    except Exception as e:  # 降级记账，不阻塞检索
        stats['degraded'] = True
        item['judged'] = 0.0
        item['meta'] = {'degraded': True, 'error': repr(e)}
    stats['judgments'] += 1
    return True


def _activate(pool, qs, qset, c, N, seeds, terms, ontology=None):
    """从高分段抽激活词，返回 ([(term, a)], 本体桥带出的词列表)。"""
    ranked = sorted(pool.values(), key=lambda it: -(it.get('judged') or 0.0))
    seed_items = [it for it in ranked if (it.get('judged') or 0.0) > 0][:seeds]
    cls_map = {}
    if not seed_items:
        return [], [], {}
    max_seed = max((it.get('judged') or 0.0) for it in seed_items) or 1.0
    df_cap = max(10, N // 10)
    acc = {}
    for it in seed_items:
        body = it['seg'].get('body') or ''
        seed_score = it.get('judged') or 0.0
        w = 0.5 + 0.5 * (seed_score / max_seed)
        g = sum(1 for t in qs if t in body) / max(1, len(qs))
        for t in retrieval.terms_of(body):
            if t in qset or len(t) <2:
                continue
            df = _df(c, t)
            if df <= 0 or df > df_cap:
                continue
            tf = body.count(t)
            if tf <= 0:
                continue
            idf = _idf(df, N)
            gname = 1.5 if (re.search(r"[0-9A-Za-z]", t)) else 1.0
            a = w * (1 + math.log(tf)) * idf * (1 + g) * gname
            if t not in acc or a > acc[t]:
                acc[t] = a
    onto_terms = []
    if ontology:
        try:
            from . import ontology_bridge
            seed_text = "\n".join((it['seg'].get('body') or '') for it in seed_items)
            base = max(acc.values()) if acc else 1.0
            for item in ontology_bridge.expand(seed_text, qset, ontology, limit=terms):
                t = str(item.get('term') or '')
                if not t:
                    continue
                a = base * float(item.get('weight') or ontology_bridge.ALIAS_WEIGHT)
                onto_terms.append(t)
                cls = item.get('cls')
                if cls:
                    cls_map[t] = list(cls)
                if t not in acc or a > acc[t]:
                    acc[t] = a
        except Exception:
            onto_terms = []
    ordered = sorted(acc.items(), key=lambda kv: -kv[1])[:terms]
    return ordered, onto_terms[:30], cls_map


def _empty_result(q, stop):
    return {'query': q, 'hits': [],
            'stats': {'candidates': 0, 'judgments': 0, 'rounds': 0,
                      'degraded': False, 'stop': stop, 'activated': [],
                      'term_lists': 0, 'interleaved': True, 'ontology_terms': [],
                      'type_filtered': 0}}


def _ids_by_instance(c, bridge, classes, limit=40):
    """best-effort：按类实例表面变体在正文里找段 id；实例表缺失时返回 []。"""
    try:
        from . import ontology_bridge
        instances = (bridge or {}).get('instances') or {}
        out = []
        seen = set()
        for cls in classes:
            for inst in instances.get(cls) or []:
                for v in ontology_bridge._surfaces(inst):
                    if not v:
                        continue
                    rows = c.execute(
                        "SELECT id FROM segs WHERE lower(body) LIKE ?",
                        ("%" + v.lower() + "%",)).fetchall()
                    for r in rows:
                        rid = r[0]
                        if rid not in seen:
                            seen.add(rid)
                            out.append(rid)
                            if len(out) >= limit:
                                return out
        return out
    except Exception:
        return []


def search(db, q, k=10, *, judge=None, candidates=None, seeds=None, terms=None,
           rounds=None, budget=None, ontology=None):
    if not db or not os.path.exists(db):
        return _empty_result(q, 'no_index')
    candidates = DEFAULTS['candidates'] if candidates is None else candidates
    seeds = DEFAULTS['seeds'] if seeds is None else seeds
    terms = DEFAULTS['terms'] if terms is None else terms
    rounds = DEFAULTS['rounds'] if rounds is None else rounds
    budget = DEFAULTS['budget'] if budget is None else budget
    rounds = max(1, int(rounds))

    stats = {'candidates': 0, 'judgments': 0, 'rounds': 0, 'degraded': False,
             'stop': 'done', 'activated': [], 'term_lists': 0,
             'interleaved': True, 'ontology_terms': [], 'type_filtered': 0}
    c = _connect(db)
    try:
        _ensure_vocab(c)
        row = c.execute("SELECT count(*) FROM segs").fetchone()
        N = int(row[0]) if row and row[0] else 1
        qs = retrieval.terms_of(q)
        qset = _question_terms(q)

        pool = {}
        expr = _match_expr(qs)
        lim = max(60, candidates * 3)
        rows = c.execute(
            "SELECT s.id,s.path,s.lf,s.lt,s.heading,s.body,s.chars,bm25(segs_fts) AS sc "
            "FROM segs_fts JOIN segs s ON s.id=segs_fts.rowid "
            "WHERE segs_fts MATCH ? ORDER BY sc LIMIT ?", (expr, lim)).fetchall()
        for r in rows[:candidates]:
            seg = _seg_row(r)
            pool[seg['id']] = {'seg': seg, 'bm25': r[7], 'act': 0.0,
                               'round': 0, 'judged': None, 'meta': None}

        # 第 0 轮判定（按 BM25 升序）
        order0 = sorted(pool.values(), key=lambda it: it['bm25'])
        for it in order0:
            if stats['judgments'] >= budget:
                stats['stop'] = 'budget'
                break
            ctx = _context_of(pool, 3)
            _judge_item(it, q, ctx, budget - stats['judgments'], stats, judge)

        activated = []
        for rnd in range(1, rounds + 1):
            if stats['stop'] == 'budget':
                break
            act, onto, cls_map = _activate(pool, qs, qset, c, N, seeds, terms, ontology)
            for t in onto:
                if t not in stats['ontology_terms']:
                    stats['ontology_terms'].append(t)
            if not act:
                stats['stop'] = 'no_terms'
                break
            activated = [t for t, _ in act]
            max_a = max(a for _, a in act) or 1.0
            lists = []
            for t, a in act:
                ids = [x[0] for x in c.execute(
                    "SELECT rowid FROM segs_fts WHERE segs_fts MATCH ? LIMIT ?",
                    ('"%s"' % t, PER_TERM_LIMIT)).fetchall()]
                classes = cls_map.get(t)
                if classes:
                    inst_ids = _ids_by_instance(c, ontology, classes)
                    if inst_ids:
                        seen = set(ids)
                        for rid in inst_ids:
                            if rid not in seen:
                                seen.add(rid)
                                ids.append(rid)
                    if ontology is not None:
                        from . import ontology_bridge
                        kept = []
                        for rid in ids:
                            row = c.execute(
                                "SELECT lower(body) FROM segs WHERE id=?",
                                (rid,)).fetchone()
                            body = (row[0] if row else '') or ''
                            if any(ontology_bridge.mentions_instance(body, cls, ontology)
                                   for cls in classes):
                                kept.append(rid)
                            else:
                                stats['type_filtered'] += 1
                        ids = kept
                if ids:
                    lists.append((t, a, ids))
            stats['term_lists'] = len(lists)
            new_ids = []
            seen_new = set()
            added = 0
            idx = 0
            while added <NEW_PER_ROUND:
                progressed = False
                for t, a, ids in lists:
                    if idx <len(ids):
                        progressed = True
                        rid = ids[idx]
                        if rid not in pool and rid not in seen_new:
                            seen_new.add(rid)
                            new_ids.append((rid, a / max_a))
                            added += 1
                            if added >= NEW_PER_ROUND:
                                break
                if not progressed:
                    break
                idx += 1
            if not new_ids:
                stats['stop'] = 'no_new'
                break
            for rid, actv in new_ids:
                r = c.execute(
                    "SELECT id,path,lf,lt,heading,body,chars FROM segs WHERE id=?",
                    (rid,)).fetchone()
                if not r:
                    continue
                seg = _seg_row(r)
                pool[seg['id']] = {'seg': seg, 'bm25': None, 'act': actv,
                                   'round': rnd, 'judged': None, 'meta': None}
            stats['rounds'] = rnd
            # 新候选判定
            new_items = [pool[rid] for rid, _ in new_ids if rid in pool]
            for it in new_items:
                if stats['judgments'] >= budget:
                    stats['stop'] = 'budget'
                    break
                ctx = _context_of(pool, 3)
                _judge_item(it, q, ctx, budget - stats['judgments'], stats, judge)
            if stats['stop'] == 'budget':
                break

        # 末轮重判前 30 条
        if stats['judgments'] <budget:
            ranked = sorted(pool.values(), key=lambda it: -(it.get('judged') or 0.0))
            ctx5 = _context_of(pool, 5)
            for it in ranked[:30]:
                if stats['judgments'] >= budget:
                    if stats['stop'] == 'done':
                        stats['stop'] = 'budget'
                    break
                _judge_item(it, q, ctx5, budget - stats['judgments'], stats, judge)
        elif stats['stop'] == 'done':
            stats['stop'] = 'budget'

        # 排序输出
        def final_score(it):
            return (it.get('judged') or 0.0) + ACT_WEIGHT * (it.get('act') or 0.0)

        def bm25_key(it):
            return it['bm25'] if it['bm25'] is not None else float('inf')

        ranked = sorted(pool.values(),
                        key=lambda it: (0 if (it.get('judged') or 0.0) >= EVIDENCE_MIN else 1,
                                        -final_score(it), bm25_key(it)))
        hits = []
        seen = set()
        per_path = {}
        limit = k * 2
        for it in ranked:
            seg = it['seg']
            key = (seg['path'], seg['lf'])
            if key in seen:
                continue
            if per_path.get(seg['path'], 0) >= 2:
                continue
            seen.add(key)
            per_path[seg['path']] = per_path.get(seg['path'], 0) + 1
            js = it.get('judged') or 0.0
            hits.append({
                'path': seg['path'],
                'line_from': seg['lf'],
                'line_to': seg['lt'],
                'heading': seg['heading'],
                'snippet': (seg['body'] or '')[:110].replace('\n', ' '),
                'score': round(final_score(it), 2),
                'round': it['round'],
                'evidence': bool(js >= EVIDENCE_MIN),
            })
            if len(hits) >= limit:
                break

        stats['candidates'] = len(pool)
        stats['activated'] = activated[:30]
        return {'query': q, 'hits': hits, 'stats': stats}
    finally:
        c.close()

def main():
    import argparse

    ap = argparse.ArgumentParser(description="证据层扩展环（O-SAG2）")
    ap.add_argument("--db", required=True)
    ap.add_argument("--q", required=True)
    ap.add_argument("--k", type=int, default=8)
    ap.add_argument("--judge", default="none", choices=("none", "local", "cloud"))
    ap.add_argument("--ontology", action="store_true", help="启用本体/词典语义桥")
    ap.add_argument("--rounds", type=int, default=DEFAULTS["rounds"])
    ap.add_argument("--budget", type=int, default=DEFAULTS["budget"])
    a = ap.parse_args()

    judge = None
    if a.judge in ("local", "cloud"):
        def judge(q, seg, ctx, _mode=a.judge):
            return decide.score(q, seg, ctx, mode=_mode)[0]

    bridge = None
    if a.ontology:
        from . import ontology_bridge
        bridge = ontology_bridge.load()

    res = search(a.db, a.q, a.k, judge=judge, rounds=a.rounds, budget=a.budget,
                 ontology=bridge)
    print(json.dumps(_clean_jsonable(res), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
