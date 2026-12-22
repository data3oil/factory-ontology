# -*- coding: utf-8 -*-
"""test_object_boundary.py — P1 对象边界门禁 pytest。"""
import json
import os
import sys

_CODES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CODES not in sys.path:
    sys.path.insert(0, _CODES)

import ontology_check as oc  # noqa: E402


def test_object_boundary_rules_loaded_and_warns():
    rep = oc.run_check(codes_dir=_CODES, skip_build=True, threshold=60)
    ob = rep.get("object_boundary")
    assert isinstance(ob, dict)
    assert ob["rules"]["mode"] == "warn"
    assert ob["stats"]["classes"] > 0
    assert any(i["category"] == "consistency" and "对象边界" in i["message"]
               for i in rep["issues"])
    assert rep["stats"]["object_boundary_candidates"] == len(ob["candidates"])


def test_object_boundary_flags_status_subclass_but_not_real_object(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "object_boundary_rules.json").write_text(json.dumps({
        "version": "1.0", "mode": "warn", "min_signals": 2,
        "criteria": {
            "identity": {"any_attrs": ["id"], "any_attr_suffix": ["_id"]},
            "lifecycle": {"any_attrs": ["status"]},
            "owner": {"any_attrs": ["owner"]},
            "relation": {"any_attr_suffix": ["_id"]},
            "auditable": {"any_attrs": ["checker"]},
        },
        "non_object_patterns": ["__.+$"], "ledger_table_patterns": ["ledger$"],
    }, ensure_ascii=False), encoding="utf-8")
    (cfg / "ontology_schema_test.json").write_text(json.dumps({
        "version": "1.0",
        "entities": [
            {"id": "Equipment", "table": "equipments", "attributes": [
                {"name": "id"}, {"name": "status"}, {"name": "owner"}]},
            {"id": "Equipment__running", "table": None, "attributes": [
                {"name": "id"}, {"name": "status"}]},
            {"id": "StatusValue", "table": "report_ledger", "attributes": [{"name": "status"}]},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    out = oc._check_object_boundary(str(tmp_path))
    ids = {c["class"] for c in out["candidates"]}
    assert "Equipment" not in ids
    assert "Equipment__running" in ids
    assert "StatusValue" in ids
    assert out["stats"]["candidates"] == len(out["candidates"])
