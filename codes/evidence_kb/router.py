"""证据检索路由：决定走精确词法、扩展环还是语义。

这是成本闸：简单问题不进扩展环，只有多跳/长题面才付扩展成本。
纯规则、零模型、可复算。
"""
import argparse
import json
import re

DEFAULT_BUDGET = {'candidates': 40, 'seeds': 5, 'terms': 12, 'rounds': 2, 'budget': 60}
LEXICAL_BUDGET = {'candidates': 40, 'seeds': 0, 'terms': 0, 'rounds': 0, 'budget': 0}
CODE_RE = re.compile(r'[A-Za-z]+[-_]?\d+|\d{3,}')
MULTIHOP_WORDS = ('为什么', '为何', '如何', '怎么', '哪些', '哪个', '对比', '相比', '关系', '关联', '影响',
                  '上游', '下游', '供应商', '对应', '分别', '属于', '追溯', '原因', '导致', '之前', '之后', '如果')


def _de_count(q):
    return q.count('的')


def _seg_note(segments):
    return '，库内 %d 段' % segments if segments else ''


def _result(mode, reason, segments):
    budget = DEFAULT_BUDGET if mode in ('expand', 'semantic') else LEXICAL_BUDGET
    return {'mode': mode, 'reason': reason + _seg_note(segments), 'budget': dict(budget)}


def route(question, *, structured_hit=False, segments=0):
    q = question if isinstance(question, str) else ''
    if structured_hit:
        return _result('structured', '已有确定性答案（规则/公理/结构化查询）', segments)
    stripped = q.strip()
    if len(stripped) <= 2:
        return _result('lexical', '题面过短，无拆解空间', segments)
    hits = [w for w in MULTIHOP_WORDS if w in q]
    if hits:
        return _result('expand', '多跳词命中：' + '、'.join(hits), segments)
    n = _de_count(q)
    if n >= 2:
        return _result('expand', '多级限定（的 x %d）' % n, segments)
    m = CODE_RE.search(q)
    if m:
        return _result('lexical', '单实体精确查询（含型号/编号）', segments)
    if len(stripped) >= 20:
        return _result('expand', '长题面，默认走两轮扩展', segments)
    return _result('lexical', '短句直接词法检索', segments)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--q', default='')
    a = ap.parse_args()
    print(json.dumps(route(a.q), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
