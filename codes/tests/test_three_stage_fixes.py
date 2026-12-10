# -*- coding: utf-8 -*-
"""双端契约审查修复回归单测：P1-2 / P2-1 / P2-3 / P3-1 / P3-2 / P3-3。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def test_axiom_fusion_exception_falls_back_to_axc(monkeypatch):
    """fusion 收口异常时必须回落 _axc，不得因 _ax 未定义抛 NameError。"""
    import api_server as api
    import qa_constants
    monkeypatch.setattr(api.v3, "answer", lambda *a, **k: qa_constants.MISS_ANSWER)
    cand = {"answer": "公理回落答案", "source": "axiom",
            "evidence": [{"entity": "X", "value": "Y", "source": "axiom"}],
            "structured": {"k": "v"}, "engines": ["axiom"]}
    monkeypatch.setattr(api, "_axiom_cand", lambda *a, **k: cand)

    def boom(*a, **k):
        raise RuntimeError("simulated fusion failure")
    monkeypatch.setattr(api.fusion, "fuse", boom)
    out = api._ask_impl(api.AskReq(question="P004 用了哪些原料", kb="food"))
    assert out["mode"] == "axiom", out
    assert out["answer"] == "公理回落答案", out
    assert out["structured"] == {"k": "v"}, out
    assert out["confidence"] == "high" and out["no_basis"] is False, out


def test_multi_entity_subquestion_keeps_original_question():
    import query_understand as qu
    q = "哪批料用了哪个供应商"
    rows = qu.decompose(q, {})
    assert len(rows) >= 2, rows
    assert all(r["question"] == q for r in rows), rows
    ents = {r["entity"] for r in rows}
    assert {"批次", "原料"} <= ents and "批" not in ents and "料" not in ents, rows


def test_multi_candidate_ambiguous_is_explicit():
    import three_stage as ts
    onto = {"instances": {"Product": ["P005"], "Supplier": ["S001"]},
            "types": {"P005": ["Product"], "S001": ["Supplier"]}}
    g = ts.grounding("P005 和 S001 的库存有多少", {})
    r = ts.entity_id(g, ontology=onto)
    assert r["skip"] and r["reason"] == "ambiguous" and r["entity"] is None, r
    one = ts.grounding("P005 的库存有多少", {})
    r1 = ts.entity_id(one, ontology={"instances": {"Product": ["P005"]},
                                     "types": {"P005": ["Product"]}})
    assert not r1["skip"] and r1["entity"] == "P005", r1


def test_all_seek_errors_report_stop_error():
    import three_stage as ts
    r = ts.answer_seek(["q1"], "P005",
                       seek=lambda sq, entity, kb: {"hits": [{}]},
                       kb="db", with_full=False)
    assert r["stats"]["stop"] == "error", r
    assert r["stats"]["detail"][0]["stop"] == "error", r
    assert r["skipped"] is True, r


def test_run_no_hits_reason_and_stable_stats():
    import three_stage as ts
    old = os.environ.get("FO_THREE_STAGE")
    os.environ["FO_THREE_STAGE"] = "1"
    try:
        onto = {"instances": {"Product": ["P005"]}, "types": {"P005": ["Product"]}}
        r = ts.run("P005 的库存有多少", {}, ontology=onto,
                   seek=lambda *a, **k: {"hits": [], "stats": {"stop": "done"}})
        assert r["skipped"] and r["reason"] == "no_hits", r
        assert isinstance(r["stats"], dict), r
        r2 = ts.run("产品有哪些", {})  # 不注入本体：无候选实体
        assert r2["skipped"] and r2["reason"] == "no_entity" and "stats" in r2, r2
    finally:
        if old is None:
            os.environ.pop("FO_THREE_STAGE", None)
        else:
            os.environ["FO_THREE_STAGE"] = old


def test_as_candidates_text_fallback_when_snippet_empty():
    from evidence_kb import memory_api as ma
    res = {"hits": [{"path": "a.md", "line_from": 1, "line_to": 2,
                     "text": "正文兜底", "evidence": True}],
           "entity": "E", "schema": None}
    cands = ma.as_candidates(res)
    assert cands and "正文兜底" in cands[0]["answer"], cands
