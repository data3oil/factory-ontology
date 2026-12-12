# -*- coding: utf-8 -*-
"""工厂本体问答 - 查询理解层。纯标准库。"""

import os

try:
    import ontology_qa_v3 as qa
except Exception:
    qa = None

_ADVICE = ("注意事项", "注意", "建议", "如何", "怎么", "风险", "隐患", "怎么办",
           "措施", "意义", "作用", "影响", "合规", "规范要求")
_DATA = ("数量", "多少", "哪些", "几个", "几条", "最大", "最小", "最长",
         "最短", "分布", "统计", "平均", "合计", "列出", "排名")
_ENTITY_WORDS = ("产品", "设备", "客户", "批次", "原料", "订单",
                 "班组", "供应商", "库存",
                 # 与引擎层 ontology_qa_v3._MEASURE 对齐, 修查询理解层实体词表漂移:
                 # 测线/炮点 是工厂本体明确支持的实体类; 项目/船/图书/质检 由 data profiling 登记。
                 "测线", "炮点", "项目", "船", "图书", "质检")
_ANAPHORA = ("它", "该", "这个", "上述", "此", "其")

# 三段协议（D-1）：只拆问，不调模型。短写归一到已识别实体类，避免"哪批料"漏掉实体。
_ENTITY_ALIAS = {"批": "批次", "料": "原料"}
_MAX_SUBQ_DEFAULT = 4


def _env_int(name, default):
    try:
        v = int(os.environ.get(name, str(default)))
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


def _constraint(q):
    """取题面里第一个数据约束词；没有则用枚举约束兜底。"""
    for w in _DATA:
        if w in q:
            return w
    return "有哪些"


def decompose(question, ctx=None, D=None):
    """把问题拆成原子子问题列表，每条只钉一个识别性约束。纯规则、不调 LLM。

    - 单约束题原样返回 1 条；
    - 多实体题（"哪批料用了哪个供应商"）按实体拆成多条；
    - 上限 FO_MAX_SUBQ（默认 4），截断时 partial=True，绝不无限追问。
    ctx 可带 D/dict/entity_cn2en，便于从 api_server 的 ctx 直接透传。
    """
    q = question if isinstance(question, str) else ""
    if not q.strip():
        return []
    if D is None and isinstance(ctx, dict):
        D = ctx.get("D") or ctx.get("dict") or None
    cap = _env_int("FO_MAX_SUBQ", _MAX_SUBQ_DEFAULT)
    try:
        found = _entities(q, D)
    except Exception:
        found = []
    cand = []
    for e in found:
        s = str((e or {}).get("mention") or "")
        if s:
            cand.append((len(s), s, str((e or {}).get("class") or "") or None))
    for short, full in _ENTITY_ALIAS.items():
        if short in q and full not in q:
            cand.append((len(short), short, None))
    cand.sort(key=lambda x: -x[0])  # 长词优先，"批次"压住"批"
    picked, seen = [], set()
    for _, s, cls in cand:
        canon = _ENTITY_ALIAS.get(s, s)
        if canon in seen:
            continue
        seen.add(canon)
        picked.append({"surface": s, "entity": canon, "class": cls})
    constraint = _constraint(q)
    if len(picked) <= 1:
        return [{"question": q, "constraint": constraint,
                 "entity": picked[0]["entity"] if picked else None,
                 "entities": picked, "partial": False}]
    out = []
    for item in picked[:cap]:
        # 保留原问题（含"用了哪个供应商"这类关系约束）；surface 只是题面短写，
        # 拼成"批有哪些/料有哪些"会丢关系且绕过归一后的实体名。
        sub = q
        out.append({"question": sub, "constraint": constraint,
                    "entity": item["entity"], "entities": [item],
                    "partial": False})
    if len(picked) > cap:
        for item in out:
            item["partial"] = True  # 预算耗尽，明确标记部分结果
    return out

# 含单字代词("此"/"其")的常见连词/多字词。若直接对单字做指代替换, 会把它们拆坏
# (如 "因此"->"因<实体>"、 "其中"->"<实体>中")。替换前用占位符保护, 替换后还原。
_ANAPHORA_PROTECT = (
    # 含"此"
    "因此", "如此", "彼此", "至此", "故此", "此外", "此时", "此后", "此前",
    "此间", "此等", "此番", "此致", "据此", "由此", "特此",
    # 含"其"
    "其中", "其实", "其次", "其他", "其余", "其后", "其间", "尤其", "极其",
    "与其", "惟其",
)


def _intent(q):
    for w in _ADVICE:
        if w in q:
            return "advice"
    for w in _DATA:
        if w in q:
            return "data_query"
    return "chitchat"


def _entities(q, D):
    out = []
    cn2en = {}
    if isinstance(D, dict):
        m = D.get("entity_cn2en")
        if isinstance(m, dict):
            cn2en = m
    # 静态基线实体类 ∪ KB profiling 动态实体类(建库时登记), 二者并集,
    # 避免查询理解层与引擎层(ontology_qa_v3._MEASURE)实体词表漂移。
    # 动态类(如 测线/炮点/船/项目/质检)覆盖静态表滞后, 保证指代/意图口径一致。
    _seen = set()
    for w in list(_ENTITY_WORDS) + list(cn2en.keys()):
        if not w or w in _seen:
            continue
        _seen.add(w)
        if w in q:
            out.append({"mention": w, "class": cn2en.get(w)})
    return out


def _ent_text(v):
    """把上下文里的实体写法收成纯文本。

    req.context 是客户端可控的 JSON：entities 里的元素可能是 dict（
    {"mention": "P005"}），直接 str() 会拼出 "{'mention': 'P005'}的库存呢"
    这种脏题面，污染检索与评测。认不出实体就返回空串，由调用方原样返回问题。
    """
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, dict):
        for k in ("mention", "entity", "name", "id"):
            x = v.get(k)
            if isinstance(x, str) and x.strip():
                return x.strip()
    return ""


def _resolve(q, ctx):
    if not isinstance(ctx, dict):
        return q
    ent = ctx.get("entities")
    rep = ""
    if isinstance(ent, list) and ent:
        rep = _ent_text(ent[0])
    if not rep:
        rep = _ent_text(ctx.get("entity"))
    if not rep:
        return q
    if not any(a in q for a in _ANAPHORA):
        return q
    # 保护含单字代词的连词(因此/其中/其实...), 避免 "因此"->"因<实体>" 误替。
    # 用占位符临时替换, 指代替换完成后再还原。占位符不含中文字, 不会被单字代词命中。
    _protected = []
    for _w in _ANAPHORA_PROTECT:
        if _w in q:
            _tok = "\x00%d\x00" % len(_protected)
            q = q.replace(_w, _tok)
            _protected.append(_w)
    # 取文本中出现位置最早的指代词(而非按 _ANAPHORA 元组声明顺序),
    # 修 "这个它的库存" 先替 "它" 的位置错乱(应按句中首现的指代词替换)。
    best_pos, best_a = -1, None
    for a in _ANAPHORA:
        p = q.find(a)
        if p != -1 and (best_pos == -1 or p < best_pos):
            best_pos, best_a = p, a
    if best_a is None:
        return q
    q = q[:best_pos] + rep + q[best_pos + len(best_a):]
    # 还原被保护的连词
    for i, _w in enumerate(_protected):
        q = q.replace("\x00%d\x00" % i, _w)
    return q


def understand(q, D, ctx=None):
    q = q if isinstance(q, str) else ""
    try:
        intent = _intent(q)
    except Exception:
        intent = "chitchat"
    try:
        entities = _entities(q, D)
    except Exception:
        entities = []
    try:
        resolved = _resolve(q, ctx)
    except Exception:
        resolved = q
    try:
        is_cross = bool(qa.is_cross_domain_data_query(q, D)) if qa else False
    except Exception:
        is_cross = False
    return {
        "intent": intent,
        "entities": entities,
        "resolved": resolved,
        "is_cross_domain": is_cross,
    }


if __name__ == "__main__":
    # advice
    r = understand("有什么需要注意的", {})
    assert r["intent"] == "advice", r
    # data_query
    r = understand("产品类型有哪些", {})
    assert r["intent"] == "data_query", r
    assert any(e["mention"] == "产品" for e in r["entities"]), r
    # 实体绑定
    r = understand("产品有哪些", {"entity_cn2en": {"产品": "Product"}})
    assert r["entities"][0]["class"] == "Product", r
    # 空 D / None 不崩
    assert understand("库存多少", None)["intent"] == "data_query"
    assert understand("", {})["intent"] == "chitchat"
    # cross_domain 可调用不崩
    r = understand("外部天气数据", {})
    assert isinstance(r["is_cross_domain"], bool), r
    # 指代消解
    r = understand("它的库存呢", {}, ctx={"entity": "P005"})
    assert "P005" in r["resolved"], r
    r = understand("它的库存呢", {}, ctx={"entities": ["P005"]})
    assert "P005" in r["resolved"], r
    # 无指代时原样
    assert understand("库存多少", {}, ctx={"entity": "P005"})["resolved"] == "库存多少"
    # 三段协议：单约束题 1 条、多实体题 >=2 条
    r = decompose("产品类型有哪些", {})
    assert len(r) == 1 and r[0]["question"] == "产品类型有哪些" and not r[0]["partial"], r
    r = decompose("哪批料用了哪个供应商", {})
    assert len(r) >= 2 and all(x.get("entity") for x in r), r
    # 子问题文本必须是原问（保留关系），不得是归一前的 surface 短写
    assert all(x["question"] == "哪批料用了哪个供应商" for x in r), r
    assert {"批次", "原料"} <= {x["entity"] for x in r}, r
    assert "批" not in {x["entity"] for x in r} and "料" not in {x["entity"] for x in r}, r
    # 预算硬闸：超上限截断并标记 partial
    os.environ["FO_MAX_SUBQ"] = "2"
    try:
        r = decompose("产品设备客户批次原料供应商各有哪些", {})
        assert len(r) <= 2 and any(x["partial"] for x in r), r
    finally:
        os.environ.pop("FO_MAX_SUBQ", None)
    print("ok")