#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ontology_bridge.py — 本体/词典语义桥。

把「同义词组、中文实体名、上下位类」变成扩展环可用的额外词项。
纯标准库、只读、零模型。
"""

import json
import os
import re

try:
    import lexicon
except ImportError:
    from .. import lexicon


ALIAS_WEIGHT = 1.2
HYPERNYM_WEIGHT = 1.0
NT_SUBCLASS = re.compile(
    r'<([^>]+)>\s+<http://www\.w3\.org/2000/01/rdf-schema#subClassOf>\s+<([^>]+)>')
NT_TYPE = re.compile(
    r'<([^>]+)>\s+<http://www\.w3\.org/1999/02/22-rdf-syntax-ns#type>\s+<([^>]+)>')


def _local(name):
    """取 IRI 本地名：按 # 或 / 切最后一段，去扩展名，下划线转空格，小写。"""
    if not name:
        return ''
    s = str(name).strip()
    s = re.split(r'[#/]', s)[-1]
    s = re.sub(r'\.[A-Za-z0-9]+$', '', s)
    s = s.replace('_', ' ')
    return s.strip().lower()


def _ok_term(t):
    """长度至少 2，或含 ASCII 字母数字。"""
    if not t:
        return False
    return len(t) >= 2 or bool(re.search(r'[A-Za-z0-9]', t))


def _add_alias(alias, surface, terms):
    surface = (surface or '').strip().lower()
    if not surface:
        return
    bucket = alias.setdefault(surface, [])
    for t in terms:
        t = (t or '').strip().lower()
        if not t or t == surface or t in bucket:
            continue
        bucket.append(t)


def _load_alias(alias):
    groups = 0
    try:
        syn = lexicon.get_synonym_groups() or {}
    except Exception:
        syn = {}
    for gname, members in syn.items():
        groups += 1
        members = list(members or [])
        all_terms = [gname] + members
        _add_alias(alias, gname, all_terms)
        for m in members:
            _add_alias(alias, m, all_terms)
    entities = 0
    try:
        cn2uri = lexicon.get_entity_cn2uri() or {}
    except Exception:
        cn2uri = {}
    for cn, uri in cn2uri.items():
        entities += 1
        _add_alias(alias, cn, [_local(uri)])
    return groups, entities


def _load_nt(nt_file, parents, sources, types=None, instances=None):
    if types is None:
        types = {}
    if instances is None:
        instances = {}
    if not nt_file or not os.path.isfile(nt_file):
        sources['nt_file'] = False
        return
    sources['nt_file'] = True
    try:
        with open(nt_file, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()
        for child, parent in NT_SUBCLASS.findall(text):
            c, p = _local(child), _local(parent)
            if c and p:
                parents.setdefault(c, [])
                if p not in parents[c]:
                    parents[c].append(p)
        for ind, cls in NT_TYPE.findall(text):
            i, c = _local(ind), _local(cls)
            if i and c:
                parents.setdefault(i, [])
                if c not in parents[i]:
                    parents[i].append(c)
                types.setdefault(i, [])
                if c not in types[i]:
                    types[i].append(c)
                instances.setdefault(c, [])
                if i not in instances[c]:
                    instances[c].append(i)
    except Exception as e:
        sources['error'] = '%s: %s' % (type(e).__name__, e)


def load(nt_file=None):
    """构建语义桥：{'alias': {...}, 'parents': {...}, 'sources': {...}}。"""
    nt_file = nt_file or os.environ.get("EVIDENCE_ONTOLOGY_NT") or None
    alias = {}
    parents = {}
    types = {}
    instances = {}
    sources = {}
    groups, entities = _load_alias(alias)
    sources['alias_groups'] = groups
    sources['entities'] = entities
    _load_nt(nt_file, parents, sources, types, instances)
    sources['instances'] = sum(len(v) for v in instances.values())
    return {'alias': alias, 'parents': parents, 'types': types,
            'instances': instances, 'sources': sources}


def _surface_in(low, surface):
    """ASCII 词要求词边界；纯数字短串直接不认（避免 2026 命中 20 这种误扩）。"""
    if not surface:
        return False
    if surface.isdigit():
        return (len(surface) >= 3
                and re.search(r'(?<!\d)' + re.escape(surface) + r'(?!\d)', low) is not None)
    if re.search(r'[a-z0-9]', surface):
        return re.search(r'(?<![a-z0-9])' + re.escape(surface) + r'(?![a-z0-9])', low) is not None
    return surface in low


def _surfaces(name):
    """入参已是 _local 结果；返回去重非空表面变体：原样、空格换连字符、去所有空格。"""
    name = (name or '').strip()
    if not name:
        return []
    out = []
    for v in (name, name.replace(' ', '-'), name.replace(' ', '')):
        if not v or v in out:
            continue
        if len(v) >= 2 or re.search(r'[A-Za-z0-9]', v):
            out.append(v)
    return out


def mentions_instance(text, cls, bridge):
    """text 是否提到 cls 的任一实例（fail-open：cls 无实例时返回 True）。"""
    insts = ((bridge or {}).get('instances') or {}).get(cls)
    if not insts:
        return True
    low = (text or '').lower()
    for ind in insts:
        for v in _surfaces(ind):
            if _surface_in(low, v):
                return True
    # 归一化兜底：正文写 V-201 / V_201 / v201 都要认本体里的「v 201」。
    # 放在 _surfaces 之后做，只补原先没认出的写法，不放宽已认出的边界。
    norm = _norm_ent(text)
    if norm:
        for ind in insts:
            key = _norm_ent(ind)
            if key and key in norm:
                return True
    return False


def _norm_ent(s):
    """归一化：去连字符/下划线/空格，转小写。"""
    return re.sub(r'[-_\s]', '', str(s or '')).lower()


def entities_in(text, bridge):
    """返回 [(实例名, [类名...]), ...]；表面变体归一化后子串匹配，最长优先，fail-open。"""
    try:
        instances = (bridge or {}).get('instances') or {}
        types = (bridge or {}).get('types') or {}
        if not instances:
            return []
        low = _norm_ent(text)
        if not low:
            return []
        cands = []
        for cls, insts in instances.items():
            for ind in (insts or []):
                key = _norm_ent(ind)
                if key and key in low:
                    cands.append((len(key), key, ind))
        cands.sort(key=lambda x: -x[0])
        out = []
        used = set()
        taken = []
        for _, key, ind in cands:
            if ind in used:
                continue
            if any(key in t for t in taken):
                continue
            used.add(ind)
            taken.append(key)
            out.append((ind, list(types.get(ind) or [])))
        return out
    except Exception:
        return []


def expand(text, qset, bridge, limit=8):
    """把 text 中命中的 surface 展开成额外词项。"""
    out = []
    seen = set()
    try:
        low = (text or '').lower()
        qs = set((q or '').strip().lower() for q in (qset or ()))
        alias = (bridge or {}).get('alias') or {}

        def hit(surface):
            if _surface_in(low, surface):
                return True
            for v in _surfaces(surface):
                if _surface_in(low, v):
                    return True
            return False

        for surface, terms in alias.items():
            if not _ok_term(surface) or surface in qs or not hit(surface):
                continue
            for term in terms:
                if not _ok_term(term) or term in qs or term == surface:
                    continue
                if term in seen:
                    continue
                seen.add(term)
                out.append({'term': term, 'reason': 'alias', 'weight': ALIAS_WEIGHT})
        # 上下位桥：种子段提到子类时，用父类词再检索一次（只加一跳，不做传递闭包）
        for child, ps in ((bridge or {}).get('parents') or {}).items():
            if child in qs or not hit(child):
                continue
            for pt in (ps or []):
                if not _ok_term(pt) or pt in qs or pt == child or pt in seen:
                    continue
                seen.add(pt)
                out.append({'term': pt, 'reason': 'hypernym', 'weight': HYPERNYM_WEIGHT,
                            'cls': ((bridge or {}).get('types') or {}).get(child) or []})
        # 实体直连（同类实例取候选段）在 expand.py 里做：_ids_by_instance 按类取段 +
        # mentions_instance 逐段过滤。这里不再产出「同类实例词」——实测会挤占
        # limit 配额，把原来能召回的泛论段挤掉，type_filtered 归零（B6 红）。
    # best-effort: 语义桥是加料，词典结构异常时退回「不加词」而不是让检索失败
    except Exception:
        pass
    out.sort(key=lambda d: (-d['weight'], -len(d['term'])))
    return out[:limit]


def main():
    bridge = load()
    print(json.dumps({
        'alias_surfaces': len(bridge['alias']),
        'parents': len(bridge['parents']),
        'sources': bridge['sources'],
    }, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
