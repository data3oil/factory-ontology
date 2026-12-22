# -*- coding: utf-8 -*-
"""test_release_and_trace.py — P3 发布协议与行动 Trace pytest。"""
import json
import os
import sys

_CODES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CODES not in sys.path:
    sys.path.insert(0, _CODES)

import asset_release  # noqa: E402
import evidence_chain  # noqa: E402
import model_advisory  # noqa: E402


def test_release_artifacts_and_withdraw(tmp_path):
    vdir = tmp_path / "v20261222_010203"
    man = asset_release.write_release(
        str(vdir), "valve", "v20261222_010203",
        assets={"lexicon": True, "ontology": True, "knowledge": True},
        hash="abc123", summary="测试发布摘要",
        actions=["inventory.replenish", "maintenance.repair"],
        ontology_version="0.6.3",
    )
    for f in ("manifest.json", "RELEASE_NOTES.md"):
        assert (vdir / f).is_file()
    disk = json.loads((vdir / "manifest.json").read_text(encoding="utf-8"))
    for k in ("version", "summary", "depends_on_actions", "ontology_version", "withdrawn"):
        assert k in disk
    assert disk["depends_on_actions"] == man["depends_on_actions"]
    assert disk["withdrawn"]["is_withdrawn"] is False
    # 依赖可复现：manifest 里的 action_id 在 codes/actions 中真实存在
    _, errs = __import__("action_registry").load_action_defs()
    assert not errs
    defs, _ = __import__("action_registry").load_action_defs()
    real_ids = {d.get("action_id") for _, d in defs}
    assert set(disk["depends_on_actions"]) <= real_ids

    notes = (vdir / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "依赖 action" in notes and "暂无撤回记录" in notes
    upd = asset_release.set_withdrawn(str(vdir), True, "发现口径错误")
    assert upd["withdrawn"]["is_withdrawn"] is True
    assert upd["withdrawn"]["events"][-1]["reason"] == "发现口径错误"
    notes2 = (vdir / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "发现口径错误" in notes2 and "暂无撤回记录" not in notes2


def test_evidence_chain_appends_action_trace(monkeypatch):
    monkeypatch.setenv("FACTORY_EVIDENCE_CHAIN", "1")
    result = {
        "answer": "设备EQ-1当前状态为报警，建议优先检修",
        "mode": "rule",
        "coverage": 0.95,
        "action_id": "maintenance.repair",
        "approval_record": "AR-0007",
        "evidence": [{"entity": "设备EQ-1", "value": "报警", "label": "状态",
                      "iri": "http://ex.org/EQ-1", "source": "rule", "rule_id": "r1"}],
    }
    chain = evidence_chain.judge(result)
    assert chain is not None
    # 原结构字段保留
    for k in ("state", "confidence", "reason", "coverage", "source", "linked", "total", "evidence"):
        assert k in chain
    # 追加 action_id 与 trace 节点
    assert chain["action_id"] == "maintenance.repair"
    tr = chain["trace"]
    assert tr["action_id"] == "maintenance.repair"
    assert tr["approval_record"] == "AR-0007"
    assert tr["facts"] and tr["facts"][0]["entity"] == "设备EQ-1"
    assert "answer" not in chain and "hit" not in chain

    out = model_advisory.attach_evidence_chain(dict(result), chain)
    assert out["answer"] == result["answer"]
    assert out["advisory"]["evidence_chain"]["trace"]["action_id"] == "maintenance.repair"
