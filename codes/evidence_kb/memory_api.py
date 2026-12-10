# -*- coding: utf-8 -*-
"""记忆端接口：只答结构化子问题（问题串 + 已锁定实体 + kb），返回带出处的证据。

只做检索与证据规整，不生成长答、不自行判置信度、不进 fusion 的确定性路径。
fail-open 纪律：无索引/无实体/检索异常一律返回空结果 + 明确 stop，不抛异常。
"""
import os
import sqlite3

import evidence_norm
import fusion

from . import expand, retrieval, router

HYBRID_SOURCE = 'hybrid'


def want_full(with_full=False):
    """默认不带全文；FO_EVIDENCE_FULL=1 时 API 层默认带，供验收场景使用。"""
    return bool(with_full) or os.environ.get('FO_EVIDENCE_FULL', '0') == '1'


def _db_home():
    home = os.environ.get('EVIDENCE_KB_HOME')
    if not home:
        home = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'data', 'evidence')
    return home


def _db_candidates(kb):
    """kb → (实际库路径, schema, 回退来源)。

    kb 可为库名、db 路径，或 {'db','schema'} 字典。按库名查找时若 <kb>.db 不存在，
    回退 default.db → public.db，并返回 fallback_from 供 stats 明示；显式路径不回退，
    保持无索引 fail-open 语义。
    """
    schema = None
    if isinstance(kb, dict):
        schema = kb.get('schema')
        p = kb.get('db') or kb.get('path') or ''
        name = 'default'
    else:
        raw = kb if isinstance(kb, str) else ''
        looks_path = bool(raw) and (os.sep in raw or '/' in raw or raw.lower().endswith('.db'))
        p = raw if looks_path else ''
        name = raw if raw and not looks_path else 'default'
    fallback_from = None
    if not p:
        home = _db_home()
        if not all(ch.isalnum() or ch in '-_' for ch in name):
            name = 'default'
        p = os.path.join(home, name + '.db')
        if not os.path.exists(p):
            for fb in ('default.db', 'public.db'):
                fp = os.path.join(home, fb)
                if os.path.exists(fp):
                    fallback_from = os.path.basename(p)
                    p = fp
                    break
    return p, schema, fallback_from


def _db_of(kb):
    """兼容旧调用：只返回 (实际库路径, schema)；回退来源见 _db_candidates。"""
    db, schema, _ = _db_candidates(kb)
    return db, schema


def _empty(subq, entity, stop, db=None, fallback_from=None):
    stats = {'candidates': 0, 'judgments': 0, 'stop': stop, 'mode': 'none'}
    if db:
        stats['db'] = os.path.basename(db)
    if fallback_from:
        stats['fallback_from'] = fallback_from
    return {'question': subq, 'entity': entity, 'hits': [], 'stats': stats}


def _full_text(db, hit):
    """原文回填：lexical 命中自带 text；expand 命中按 path+lf 回查段落正文。"""
    t = hit.get('text')
    if isinstance(t, str) and t:
        return t
    try:
        c = sqlite3.connect(db)
        row = c.execute('SELECT body FROM segs WHERE path=? AND lf=? LIMIT 1',
                        (hit.get('path'), hit.get('line_from'))).fetchone()
        c.close()
        return row[0] if row and row[0] else ''
    except Exception:
        return ''


def _ev_of(hits, schema=None, entity=None, source=HYBRID_SOURCE):
    """iri/class 复用 evidence_norm.normalize_evidence 口径，不新造。"""
    raw = []
    ns = schema.get('namespace') if isinstance(schema, dict) else None
    cls = (schema.get('class') or 'EvidenceSegment') if ns else None
    for h in (hits or []):
        raw.append({
            'entity': entity or h.get('heading') or h.get('path'),
            'class': h.get('class') or cls,
            'attr': 'segment',
            'value': h.get('snippet') or '',
            'source': source,
            'score': h.get('score'),
            'trace': '%s:%s-%s' % (h.get('path'), h.get('line_from'), h.get('line_to')),
        })
    return evidence_norm.normalize_evidence(raw, schema, source=source)


def ask_subquestion(subq, entity, kb, budget=None, with_full=False):
    """取一条结构化子问题的证据。长题面按 router 的 expand 分支处理，但不做生成。

    返回 {'question','entity','hits':[...],'stats':{...}}；hits 的 iri/class 由
    evidence_norm 归一口径给出；with_full=True 时才带 full_text/char_span。
    """
    q = subq if isinstance(subq, str) else str(subq or '')
    if not q.strip():
        return _empty(q, entity, 'empty_question')
    if not entity:
        return _empty(q, entity, 'no_entity')
    with_full = want_full(with_full)
    db, schema, fallback_from = _db_candidates(kb)
    if not db or not os.path.exists(db):
        return _empty(q, entity, 'no_index', db=db, fallback_from=fallback_from)
    try:
        route = router.route(q)
        mode = route.get('mode') or 'lexical'
        if len(q) > 60 and mode == 'lexical':
            mode = 'expand'  # 长题面不生成、只多跑扩展环
        if mode in ('expand', 'semantic'):
            b = dict(router.DEFAULT_BUDGET)
            try:
                if isinstance(budget, dict):
                    b.update(budget)
            except Exception:
                pass
            res = expand.search(db, q, 10, **b)
            rows = res.get('hits') or []
            stats = dict(res.get('stats') or {})
        elif mode == 'lexical':
            rows = retrieval.search(db, q, 10)
            stats = {'stop': 'done', 'candidates': len(rows)}
        else:
            return _empty(q, entity, 'structured_skip')
    except Exception as exc:  # 检索层异常同样 fail-open，不往上抛
        out = _empty(q, entity, 'search_error', db=db, fallback_from=fallback_from)
        out['stats']['error'] = repr(exc)[:120]
        return out

    hits = []
    for r in rows:
        h = {'path': r.get('path'), 'line_from': r.get('line_from'),
             'line_to': r.get('line_to'), 'heading': r.get('heading'),
             'snippet': r.get('snippet'), 'score': r.get('score'),
             'evidence': bool(r.get('evidence')), 'round': r.get('round')}
        if with_full:
            h['full_text'] = _full_text(db, r)
            h['char_span'] = [r.get('line_from'), r.get('line_to')]
        hits.append(h)
    evs = _ev_of(hits, schema, entity)
    for h, e in zip(hits, evs):
        h['iri'] = e.get('iri')
        h['class'] = e.get('class')
    stats['route'] = mode
    stats['kb'] = db
    stats['db'] = os.path.basename(db)
    if fallback_from:
        stats['fallback_from'] = fallback_from
    return {'question': q, 'entity': entity, 'hits': hits, 'stats': stats,
            'schema': schema}


def as_candidates(result, top_k=None):
    """把记忆端结果转成 fusion.fuse() 能直接吃的 candidate 列表（source=hybrid）。"""
    result = result if isinstance(result, dict) else {}
    hits = [h for h in (result.get('hits') or []) if isinstance(h, dict)]
    if top_k:
        hits = hits[:top_k]
    if not hits:
        return []
    ev = _ev_of(hits, result.get('schema'), result.get('entity'))
    for e, h in zip(ev, hits):
        if h.get('full_text'):
            e['quote'] = h['full_text']  # fusion._coverage() 已认 quote
    # snippet 为空时依次用 text/full_text 兜底：证据已取到就别整批丢掉
    parts = []
    for h in hits[:3]:
        for key in ('snippet', 'text', 'full_text'):
            v = h.get(key)
            if isinstance(v, str) and v.strip():
                parts.append(v.strip())
                break
    answer = '\n'.join(parts)
    if not answer:
        return []
    return [{'answer': answer, 'source': HYBRID_SOURCE,
             'score': fusion.CAND_SCORE[HYBRID_SOURCE],
             'engines': [HYBRID_SOURCE], 'evidence': ev, 'structured': None}]


if __name__ == '__main__':
    out = ask_subquestion('V-201 的材质', 'V-201', 'default')
    assert isinstance(out, dict) and 'hits' in out, out
    assert as_candidates(out) is not None
    miss = ask_subquestion('V-201 的材质', 'V-201',
                           os.path.join(_db_home(), 'no_such_kb.db'))
    assert miss['stats']['stop'] == 'no_index', miss
    print('ok')
