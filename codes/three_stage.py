# -*- coding: utf-8 -*-
"""三段协议编排骨架：Grounding → Entity ID → Answer seeking。纯标准库、零模型。

灰度开关 FO_THREE_STAGE：默认 0（关），仅 1 启用；关时 run() 立即返回 skipped，
不触碰任何检索路径。三段只作用于检索类候选；rule/logical/axiom 确定性答案
走 api_server 原路径，不受本协议影响。每段独立可禁用、预算耗尽返回部分结果。
"""
import os

import query_understand as _qu


def _env_int(name, default):
    try:
        v = int(os.environ.get(name, str(default)))
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


def enabled():
    """三段协议是否启用。默认关，线上行为不因本次改造漂移。"""
    return os.environ.get("FO_THREE_STAGE", "0") == "1"


def _attrs(question):
    """题面里的约束词集合（事实线索的类内属性）。"""
    q = question if isinstance(question, str) else ""
    return sorted({w for w in _qu._DATA if w in q})


def grounding(question, D=None, ctx=None):
    """第一段：复用 understand() 的 entities/intent，产出可核对的事实线索。"""
    u = _qu.understand(question, D or {}, ctx)
    clues = []
    for e in (u.get("entities") or []):
        clues.append({"entity": e.get("mention"), "class": e.get("class"),
                      "attrs": _attrs(question)})
    if not clues:
        clues.append({"entity": None, "class": None, "attrs": _attrs(question)})
    return {"question": question, "intent": u.get("intent"),
            "resolved": u.get("resolved"), "clues": clues,
            "is_cross_domain": u.get("is_cross_domain")}


def entity_id(clues, ontology=None, text=None):
    """第二段：复用 ontology_bridge.entities_in()/mentions_instance() 收窄到唯一实体。

    候选为 0 时返回空实体并 skip=True，明确跳过第三段；多候选时只认线索真正点名的
    实例表面，判不出来则 skip=True/reason=ambiguous，绝不静默取第一个。
    """
    clues = clues if isinstance(clues, dict) else {}
    if not text:
        text = clues.get("resolved") or clues.get("question") or ""
    try:
        from evidence_kb import ontology_bridge as _ob
    except Exception:
        _ob = None
    ents = []
    if ontology and _ob is not None:
        try:
            ents = list(_ob.entities_in(text, ontology) or [])
        except Exception:
            ents = []
        if not ents:
            # 类级约束：题面只点类时，用 mentions_instance 判定类内是否有实例线索
            try:
                for clue in (clues.get("clues") or []):
                    cls = clue.get("class") or clue.get("entity")
                    if cls and _ob.mentions_instance(text, cls, ontology):
                        ents.append((cls, [cls]))
            # best-effort: 类级实体线索匹配失败可忽略，下方 no_candidate 兜底
            except Exception:
                pass
    if not ents:
        return {"entity": None, "classes": [], "candidates": [],
                "skip": True, "reason": "no_candidate"}
    if len(ents) == 1:
        return {"entity": ents[0][0], "classes": list(ents[0][1] or []),
                "candidates": ents, "skip": False, "reason": "unique"}
    # named 只收题面里真实出现的实例表面：静态类级词（如"库存"）不算点名。
    named = set()
    if _ob is not None:
        for clue in (clues.get("clues") or []):
            surface = str(clue.get("entity") or "").strip()
            if not surface:
                continue
            try:
                for name, _ in _ob.entities_in(surface, ontology):
                    named.add(name)
                for name, _ in ents:
                    if any(v.lower() == surface.lower()
                           or surface.lower() in v.lower()
                           for v in _ob._surfaces(name)):
                        named.add(name)
            # best-effort: 线索表面不是实例名时忽略，交给下方歧义判定
            except Exception:
                pass
    matched = [name for name, _ in ents if name in named]
    if len(matched) == 1:
        for name, classes in ents:
            if name == matched[0]:
                return {"entity": name, "classes": list(classes or []),
                        "candidates": ents, "skip": False, "reason": "narrowed_by_clue"}
    return {"entity": None, "classes": [], "candidates": ents,
            "skip": True, "reason": "ambiguous"}


def _sq_text(sq):
    if isinstance(sq, dict):
        return str(sq.get("question") or sq.get("text") or "")
    return str(sq or "")


def answer_seek(subquestions, entity, *, seek=None, budget=None, kb=None, with_full=None):
    """第三段：逐条子问题回调记忆端（D-2 提供），攒够证据返回候选 list。

    seek 可注入（便于探针/隔离）；未注入时惰性 import memory_api.ask_subquestion。
    注入的 seek 默认签名为 (sq, entity, kb)；显式传 with_full 时需接受第 4 个
    with_full 关键字参数，全失败时 stats.stop='error'。
    """
    subquestions = list(subquestions or [])
    if not subquestions:
        return {"hits": [], "stats": {"subquestions": 0, "stop": "empty"},
                "skipped": True}
    if seek is None:
        try:
            from evidence_kb import memory_api
            seek = memory_api.ask_subquestion
        except Exception as exc:
            return {"hits": [], "stats": {"subquestions": 0, "stop": "no_memory_api",
                                          "error": repr(exc)}, "skipped": True}
    cap = budget or _env_int("FO_MAX_SUBQ", 4)
    hits, stats = [], []
    for idx, sq in enumerate(subquestions[:cap]):
        try:
            r = seek(_sq_text(sq), entity, kb) if with_full is None else \
                seek(_sq_text(sq), entity, kb, with_full=with_full)
            r = r if isinstance(r, dict) else {}
            hits.extend([h for h in (r.get("hits") or []) if isinstance(h, dict)])
            stats.append({"subquestion": _sq_text(sq),
                          "stop": (r.get("stats") or {}).get("stop", "done"),
                          "n": len(r.get("hits") or [])})
        except Exception as exc:  # 单条失败不影响其余子问题
            stats.append({"subquestion": _sq_text(sq), "stop": "error",
                          "error": repr(exc)})
    ok = any(d.get("stop") != "error" for d in stats)
    return {"hits": hits, "stats": {"subquestions": len(stats), "detail": stats,
                                    "stop": "done" if ok else "error"},
            "skipped": not hits}


def run(question, D=None, ctx=None, ontology=None, seek=None, kb=None, with_full=None):
    """编排三段。默认关时返回 skipped=disabled；无候选实体时跳过第三段。"""
    if not enabled():
        return {"skipped": True, "reason": "disabled", "subquestions": [], "hits": []}
    g = grounding(question, D, ctx)
    subqs = _qu.decompose(question, ctx, D)
    ei = entity_id(g, ontology=ontology)
    base = {"grounding": g, "entity_id": ei, "subquestions": subqs,
            "stats": {"subquestions": 0, "detail": [], "stop": "skipped"}}
    if ei.get("skip"):
        out = dict(base)
        reason = ei.get("reason") or "no_entity"
        out.update({"skipped": True,
                    "reason": "no_entity" if reason == "no_candidate" else reason,
                    "hits": []})
        return out
    ans = answer_seek(subqs, ei["entity"], seek=seek, kb=kb, with_full=with_full)
    out = dict(base)
    out.update({"skipped": ans.get("skipped", False),
                "reason": "answered" if ans["hits"] else "no_hits",
                "hits": ans["hits"], "stats": ans["stats"]})
    return out


if __name__ == "__main__":
    # 默认关
    assert not enabled()
    r = run("产品有哪些")
    assert r["skipped"] and r["reason"] == "disabled", r
    # 单约束 / 多实体
    assert len(_qu.decompose("产品类型有哪些", {})) == 1
    assert len(_qu.decompose("哪批料用了哪个供应商", {})) >= 2
    # 无候选实体 → 第三段跳过
    os.environ["FO_THREE_STAGE"] = "1"
    try:
        r = run("产品有哪些", {})
        assert r["entity_id"]["skip"] and r["reason"] == "no_entity", r
        assert r["hits"] == [], r
        # 有唯一实体 → 走 fake 记忆端
        onto = {"instances": {"Product": ["P005"]}, "types": {"P005": ["Product"]}}
        seen = []

        def fake_seek(sq, entity, kb, with_full=None):
            seen.append((sq, entity))
            return {"hits": [{"path": "x.md", "snippet": sq}], "stats": {"stop": "done"}}

        r = run("P005 的库存有多少", {}, ontology=onto, seek=fake_seek)
        assert not r["skipped"] and len(r["hits"]) == 1, r
        assert seen and seen[0][1] == "P005", seen
        # 无子问题时第三段跳过
        assert answer_seek([], "P005", seek=fake_seek)["skipped"]
    finally:
        os.environ.pop("FO_THREE_STAGE", None)
    print("ok")
