# -*- coding: utf-8 -*-
"""action_registry pytest — P0 行动定义层。"""
import json
import os
import subprocess
import sys

_CODES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CODES not in sys.path:
    sys.path.insert(0, _CODES)

import action_registry as ar  # noqa: E402


def test_validate_all_action_defs_passes():
    rep = ar.validate_all()
    assert rep["ok"] is True, rep["errors"]
    assert rep["count"] >= 2
    ids = {a["action_id"] for a in rep["actions"]}
    assert {"inventory.replenish", "maintenance.repair"} <= ids


def test_validate_action_def_catches_bad_refs_and_version():
    defs, _errs = ar.load_action_defs()
    base = dict(defs[0][1])
    bad = dict(base)
    bad["target_kind"] = "NoSuchClass"
    bad["version"] = "1.0"
    bad["effects"] = [{"kind": "suggestion", "attr": "no_such_attr"}]
    errs = ar.validate_action_def(bad, seen_ids={bad["action_id"]})
    assert any("target_kind" in e for e in errs)
    assert any("version" in e for e in errs)
    assert any("no_such_attr" in e for e in errs)
    assert any("重复" in e for e in errs)


def test_approval_threshold_from_config():
    policy = ar.load_action_policy()
    assert policy["actions"]["inventory.replenish"]["min_reorder_qty_for_approval"] == 5
    assert ar.approval_threshold_met("inventory.replenish", {"reorder_qty": 5}, policy) is True
    assert ar.approval_threshold_met("inventory.replenish", {"reorder_qty": 2}, policy) is False


def test_state_machine_and_unapproved_execute_rejected(tmp_path):
    reg = ar.ActionRegistry(audit_db=str(tmp_path / "action_audit.db"))
    rec = reg.propose("inventory.replenish",
                      {"sku": "V01", "stock": 5, "safety_stock": 10, "reorder_qty": 5})
    assert rec["status"] == "proposed"
    # 未审批 execute 必须拒绝并带错误码
    try:
        reg.execute(rec["record_id"])
        raise AssertionError("未审批执行应当被拒")
    except ar.ActionError as e:
        assert e.code == "action_not_approved"
    rec = reg.validate(rec["record_id"])
    assert rec["status"] == "validated"
    rec = reg.approve(rec["record_id"], approver="仓管")
    assert rec["status"] == "approved"
    rec = reg.execute(rec["record_id"], actor="仓管")
    assert rec["status"] == "executed"
    rec = reg.mark_audited(rec["record_id"])
    assert rec["status"] == "audited"
    rec = reg.close(rec["record_id"])
    assert rec["status"] == "closed"
    assert reg.audit.verify_chain()[0] is True


def test_dry_run_deterministic_and_audit_has_action_id(tmp_path):
    reg = ar.ActionRegistry(audit_db=str(tmp_path / "dry_audit.db"))
    rec = reg.propose("inventory.replenish",
                      {"sku": "V01", "stock": 5, "safety_stock": 10, "reorder_qty": 5})
    rec = reg.validate(rec["record_id"])
    d1 = reg.dry_run(rec["record_id"])
    d2 = reg.dry_run(rec["record_id"])
    assert d1["result"] == d2["result"]
    assert d1["writes_business_tables"] is False
    assert reg.records[rec["record_id"]]["status"] == "validated"
    decisions = reg.audit.decisions(category="action")
    assert decisions and all(x.get("action_id") == "inventory.replenish" for x in decisions)


def test_wrap_decisions_proposed_validated(tmp_path):
    reg = ar.ActionRegistry(audit_db=str(tmp_path / "wrap_audit.db"))
    inv = reg.suggest_from_decision("inventory", {"sku": "V02", "stock": 3, "safety_stock": 10})
    assert inv and inv[0]["status"] == "validated"
    assert inv[0]["action_id"] == "inventory.replenish"
    mnt = reg.suggest_from_decision("maintenance", {
        "today": "2026-09-02",
        "devices": [{"device_id": "EQ-0001", "device_name": "AGV小车", "status": "alarm",
                     "priority": "P1", "recent_faults": [], "spare_parts": []}],
    })
    assert mnt and mnt[0]["status"] == "validated"
    assert mnt[0]["action_id"] == "maintenance.repair"


def test_cli_validate_returns_json_ok():
    r = subprocess.run([sys.executable, os.path.join(_CODES, "action_registry.py"), "--validate"],
                       cwd=_CODES, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    doc = json.loads(r.stdout)
    assert doc["ok"] is True and doc["count"] >= 2


def test_cli_dry_flag(tmp_path):
    r = subprocess.run([sys.executable, os.path.join(_CODES, "action_registry.py"),
                        "--action", "inventory.replenish", "--dry",
                        "--params", '{"sku":"V01","stock":5,"safety_stock":10,"reorder_qty":5}',
                        "--audit-db", str(tmp_path / "dry_cli.db")],
                       cwd=_CODES, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    doc = json.loads(r.stdout)
    assert doc["ok"] is True and doc["dry_run_requested"] is True
    assert doc["dry_run"]["writes_business_tables"] is False


def test_revert_transition(tmp_path):
    reg = ar.ActionRegistry(audit_db=str(tmp_path / "rev.db"))
    rec = reg.propose("maintenance.repair", {
        "id": "EQ-1", "name": "AGV", "score": 5, "action": "建议优先检修"})
    rec = reg.validate(rec["record_id"])
    rec = reg.approve(rec["record_id"])
    rec = reg.execute(rec["record_id"])
    rec = reg.revert(rec["record_id"], reason="人工撤回")
    assert rec["status"] == "reverted"
