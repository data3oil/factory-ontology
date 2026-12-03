# -*- coding: utf-8 -*-
"""证据判定三档：覆盖率档 / 本地判定模型档 / 云端判定模型档。

三档口径（按优先级选档，见 score）：
  1) 云端档：mode == 'cloud' 且 EVIDENCE_JUDGE_CLOUD == '1' 且 EVIDENCE_JUDGE_CLOUD_URL 非空；
     走 OpenAI 兼容 chat 接口，取 choices[0].message.content 里第一个 0~1 小数。
  2) 本地档：EVIDENCE_JUDGE_URL 非空；POST {question, candidate, context}，取回 score 类字段。
  3) 覆盖率档：默认兜底，用 terms_of 的 IDF 词覆盖率打分（不依赖任何外部服务）。

硬口径：判定失败绝不抛异常、只降级并记账——score 永远返回 (float, meta)，
meta 至少含 tier / degraded / why；降级时额外记 fallback_from，错误摘要截断 100 字符。
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
import urllib.request

from .retrieval import terms_of, NUM_RE

TIMEOUT = float(os.environ.get('EVIDENCE_JUDGE_TIMEOUT', '2.5'))
MIN_COV_SUPPORTED = 0.45

_SCORE_KEYS = ('score', 'probability', 'relevance', 'confidence')
_NUM_IN_TEXT = re.compile(r'[01](?:\.\d+)?')


def _clamp(x):
    return 0.0 if x <0.0 else (1.0 if x > 1.0 else x)


def _coverage(q, seg):
    terms = terms_of(q)
    if not terms:
        return 0.0
    seg = seg or {}
    heading = seg.get('heading') or ''
    body = seg.get('body') or ''
    hay = (str(heading) + ' ' + str(body)).lower()
    hit = sum(1 for t in terms if t in hay)
    cov = float(hit) / float(len(terms))
    if len(str(body)) <20:
        cov *= 0.8
    return _clamp(cov)


def _seg_text(seg):
    seg = seg or {}
    heading = seg.get('heading') or ''
    body = seg.get('body') or ''
    return (str(heading) + '\n' + str(body))[:1500]


def _parse_score(obj):
    if not isinstance(obj, dict):
        return None
    for k in _SCORE_KEYS:
        if k in obj:
            try:
                return _clamp(float(obj[k]))
            except (TypeError, ValueError):
                return None
    return None


def _ask_json(url, payload, headers=None):
    data = json.dumps(payload).encode('utf-8')
    hdrs = {'Content-Type': 'application/json'}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _ask_local(q, seg, context):
    url = os.environ.get('EVIDENCE_JUDGE_URL')
    payload = {
        'question': q,
        'candidate': _seg_text(seg),
        'context': (context or '')[:1200],
    }
    s = _parse_score(_ask_json(url, payload))
    if s is None:
        raise ValueError('本地判定返回无可用分数')
    return s


def available():
    return {
        'coverage': True,
        'local': bool(os.environ.get('EVIDENCE_JUDGE_URL')),
        'cloud': bool(os.environ.get('EVIDENCE_JUDGE_CLOUD') == '1'
                      and os.environ.get('EVIDENCE_JUDGE_CLOUD_URL')),
    }


def _ask_cloud(q, seg, context):
    url = os.environ.get('EVIDENCE_JUDGE_CLOUD_URL')
    key = os.environ.get('EVIDENCE_JUDGE_CLOUD_KEY') or ''
    model = os.environ.get('EVIDENCE_JUDGE_CLOUD_MODEL') or 'judge'
    payload = {
        'model': model,
        'messages': [
            {'role': 'system',
             'content': '只判断候选段是否提供回答问题所必需的事实，只输出 0 到 1 的小数。'},
            {'role': 'user',
             'content': '问题：%s\n已选证据：%s\n候选段：%s' % (
                 q, (context or '')[:1200], _seg_text(seg))},
        ],
        'temperature': 0,
    }
    headers = {'Authorization': 'Bearer ' + key}
    obj = _ask_json(url, payload, headers)
    content = obj['choices'][0]['message']['content']
    m = _NUM_IN_TEXT.search(str(content))
    if not m:
        raise ValueError('云端判定返回无 0~1 小数')
    return _clamp(float(m.group(0)))


def _sha16(text):
    return hashlib.sha1((text or '').encode('utf-8')).hexdigest()[:16]


def _cache_read(db, qh, sh, ch):
    row = db.execute(
        'SELECT score, tier FROM judge_cache WHERE qh=? AND sh=? AND ch=?',
        (qh, sh, ch)).fetchone()
    return row


def _cache_write(db, qh, sh, ch, score, tier):
    db.execute(
        'INSERT OR REPLACE INTO judge_cache(qh,sh,ch,score,tier,ts) VALUES(?,?,?,?,?,?)',
        (qh, sh, ch, float(score), tier, time.time()))
    db.commit()


def _ensure_cache(db):
    db.execute(
        'CREATE TABLE IF NOT EXISTS judge_cache('
        'qh TEXT, sh TEXT, ch TEXT, score REAL, tier TEXT, ts REAL,'
        ' PRIMARY KEY(qh,sh,ch))')
    db.commit()


def _pick_tier(mode):
    if mode == 'cloud' and available()['cloud']:
        return 'cloud'
    if os.environ.get('EVIDENCE_JUDGE_URL'):
        return 'local'
    return 'coverage'


def _cov_meta():
    return {'tier': 'coverage', 'degraded': False, 'why': 'IDF 词覆盖'}


def _degraded_meta(tier, err, fallback_from):
    return {
        'tier': 'coverage',
        'degraded': True,
        'why': '%s 判定失败，降级覆盖率：%s' % (tier, str(err)[:100]),
        'fallback_from': fallback_from,
    }


def _judge(q, seg, context, tier):
    if tier == 'local':
        return _ask_local(q, seg, context), {
            'tier': 'local', 'degraded': False, 'why': '本地判定模型'}
    return _ask_cloud(q, seg, context), {
        'tier': 'cloud', 'degraded': False, 'why': '云端判定模型'}


def score(q, seg, context=None, db=None, mode=None):
    try:
        q = q or ''
        tier = _pick_tier(mode)
        qh = _sha16(q)
        sh = _sha16(_seg_text(seg))
        ch = _sha16(context or '')
        if db is not None:
            try:
                _ensure_cache(db)
                row = _cache_read(db, qh, sh, ch)
                if row is not None:
                    meta = {'tier': row[1], 'degraded': False,
                            'why': '缓存命中', 'cached': True}
                    return _clamp(float(row[0])), meta
            # best-effort: 判定缓存表缺失/损坏时按未命中处理，不影响判定本身
            except Exception:
                pass
        if tier == 'coverage':
            return _coverage(q, seg), _cov_meta()
        try:
            s, meta = _judge(q, seg, context, tier)
        except Exception as e:
            return _coverage(q, seg), _degraded_meta(tier, e, tier)
        if db is not None:
            try:
                _cache_write(db, qh, sh, ch, s, meta['tier'])
            # best-effort: 缓存写失败只影响下次命中率，不回滚判定结果
            except Exception:
                pass
        return _clamp(float(s)), meta
    except Exception as e:
        return 0.0, {'tier': 'coverage', 'degraded': True,
                     'why': '判定异常：%s' % str(e)[:100]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--q', default='')
    ap.add_argument('--file', default=None)
    ap.add_argument('--mode', default='coverage',
                    choices=['coverage', 'local', 'cloud'])
    a = ap.parse_args()
    body = ''
    if a.file:
        if not os.path.exists(a.file):
            print('文件不存在：%s' % a.file)
            return 2
        with open(a.file, 'r', encoding='utf-8', errors='replace') as f:
            body = f.read()
    s, meta = score(a.q, {'heading': '', 'body': body}, mode=a.mode)
    print(json.dumps({'score': s, 'meta': meta}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
