# -*- coding: utf-8 -*-
"""检索侧重排：记忆端 top-k 之后、fusion 之前，纯标准库确定性打分。

只改候选顺序与 top-k 截取，不改 hit 的 snippet/score 原值（原文与判定分保留可回溯）。
因子三项：查询词覆盖率（复用 decide._coverage）、位置信号、判定档位。
FO_RERANK=0 可关（默认开）；任何异常/证据全丢一律回落原序列。
不产生 confidence —— 置信度只由 fusion._coverage() 给。
"""
import os

from . import decide, retrieval

# 权重集中一处；调权重须过 A/B 零回归，红了回退，不许调到绿。
RERANK_W = {'coverage': 0.5, 'position': 0.3, 'tier': 0.2}
_LOCAL_TIERS = ('local', 'cloud')


def enabled():
    return os.environ.get('FO_RERANK', '1') != '0'


def _seg_of(hit):
    return {'heading': hit.get('heading') or '',
            'body': hit.get('snippet') or hit.get('text') or ''}


def coverage_factor(question, hit):
    """复用 decide._coverage 口径，不另造覆盖率。"""
    try:
        return float(decide._coverage(question, _seg_of(hit)))
    except Exception:
        return 0.0


def position_factor(question, hit):
    """命中词在 snippet 中的密度与靠前程度；答案在段首/段中优先。"""
    text = hit.get('snippet') or hit.get('text') or ''
    if not text:
        return 0.0
    terms = retrieval.terms_of(question)
    if not terms:
        return 0.0
    n = float(len(text))
    found = []
    for t in terms:
        i = text.find(t)
        if i >= 0:
            found.append(max(0.0, 1.0 - i / n))
    if not found:
        return 0.0
    density = min(1.0, len(found) / float(len(terms)))
    return 0.5 * (sum(found) / len(found)) + 0.5 * density


def tier_factor(question, hit, db=None):
    """local/cloud 档 > coverage 档；失败降级不加分。

    只有覆盖率档可用时，decide.score 的结果恒为 _cov_meta()（tier=coverage,
    degraded=False），直接取档位值可省掉每条 hit 的哈希开销；有判定模型时仍走
    decide.score 单一口径，不在这里另造判定。
    """
    try:
        av = decide.available()
        if av.get('coverage') and not av.get('local') and not av.get('cloud'):
            return 0.5
        # db 透传给 judge_cache：判定档启用时复用缓存，避免每条 hit 一次外部 HTTP
        _, meta = decide.score(question, _seg_of(hit), db=db)
    except Exception:
        return 0.0
    meta = meta or {}
    if meta.get('degraded'):
        return 0.0
    tier = meta.get('tier')
    if tier in _LOCAL_TIERS:
        return 1.0
    if tier == 'coverage':
        return 0.5
    return 0.0


def score_hit(hit, question, db=None):
    return (RERANK_W['coverage'] * coverage_factor(question, hit)
            + RERANK_W['position'] * position_factor(question, hit)
            + RERANK_W['tier'] * tier_factor(question, hit, db=db))


def rerank(hits, question, k=5, *, force=None, db=None):
    """返回重排后的新列表；元素为原 hit 的浅拷贝，snippet/score 原值不动。

    evidence=True 的 hit 始终排在 evidence=False 之前（硬分箱，不丢证据）。
    db 为可选 sqlite3 连接，透传 decide.score 复用 judge_cache（判定档避免逐条 HTTP）。
    """
    hits = list(hits or [])
    if not hits:
        return []
    k = max(1, int(k or 5))
    on = enabled() if force is None else bool(force)
    fallback = [dict(h) for h in hits[:k]]
    if not on:
        return fallback
    try:
        keyed = [(score_hit(h, question, db=db), i, h) for i, h in enumerate(hits)]
        # 先按证据真假分箱，再按重排分、原序稳定排序
        keyed.sort(key=lambda x: (0 if x[2].get('evidence') else 1, -x[0], x[1]))
        out = [dict(h) for _, _, h in keyed[:k]]
        # 原序列有证据为真而重排后一条不剩 → 回落原序列
        if any(bool(h.get('evidence')) for h in hits) and \
                not any(bool(h.get('evidence')) for h in out):
            return fallback
        return out
    except Exception:
        return fallback


if __name__ == '__main__':
    hits = [
        {'snippet': '无关流程说明', 'score': 0.9, 'evidence': False},
        {'snippet': 'V-201 球阀的阀体材质为 CF8M', 'score': 0.6, 'evidence': True},
    ]
    first = rerank(hits, 'V-201 的材质', k=2, force=True)
    assert first[0]['evidence'] is True and first[0]['snippet'] == hits[1]['snippet'], first
    assert all('confidence' not in h for h in first), first
    off = rerank(hits, 'V-201 的材质', k=2, force=False)
    assert off[0]['snippet'] == hits[0]['snippet'], off
    print('ok')
