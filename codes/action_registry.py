#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""action_registry.py — 行动定义层注册表（P0，旁路，不接主链）。

职责：
  * 读取 codes/actions/*.action.json，校验字段、引用对象类/属性、action_id 唯一与语义版本；
  * 审批阈值只从 config/action_policy.json 读，不在 action JSON 里写死；
  * 把 inventory_decision / maintenance_decision 的结论包装成行动建议（proposed → validated）；
  * 统一状态机：proposed → validated → approved → executed → audited → closed / reverted；
    未审批只允许 dry-run，execute 直接拒绝并给错误码；
  * dry-run 与状态变更写 AuditChain.record_decision（审计条含 action_id），业务表零写入。

CLI：
  python action_registry.py --validate
  python action_registry.py --decision inventory --params '{"sku":"V01","stock":5}'
  python action_registry.py --action inventory.replenish --params '{"sku":"V01","stock":5,"safety_stock":10,"reorder_qty":5}'
"""
import argparse
import importlib.util
import json
import os
import re
import sys
import tempfile
from datetime import datetime

CODES_DIR = os.path.dirname(os.path.abspath(__file__))
if CODES_DIR not in sys.path:
    sys.path.insert(0, CODES_DIR)

from audit_chain import AuditChain  # noqa: E402

ACTIONS_DIR = os.path.join(CODES_DIR, "actions")
CONFIG_DIR = os.path.join(CODES_DIR, "config")

REQUIRED_FIELDS = (
    "action_id", "version", "title", "target_kind", "preconditions", "params",
    "effects", "impact_scope", "approval_policy", "dry_run", "compensate", "audit",
)
KNOWN_DECISIONS = ("inventory_decision", "maintenance_decision")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
ACTION_ID_RE = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")
PARAM_TYPES = ("string", "integer", "number", "boolean", "object", "array")
STATES = ("proposed", "validated", "approved", "executed", "audited", "closed", "reverted")


class ActionError(Exception):
    """行动层显式错误（带稳定错误码，不静默吞掉）。"""

    def __init__(self, code, message, detail=None):
        self.code = code
        self.message = message
        self.detail = detail or {}
        super().__init__("%s: %s" % (code, message))

    def to_dict(self):
        return {"code": self.code, "message": self.message, "detail": self.detail}


def _load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _schema_entities(config_dir=CONFIG_DIR):
    """汇总 config/ontology_schema*.json 的对象类与属性集合：{class_id: set(attrs)}。"""
    out = {}
    for fn in sorted(os.listdir(config_dir)):
        if not (fn.startswith("ontology_schema") and fn.endswith(".json")):
            continue
        try:
            doc = _load_json(os.path.join(config_dir, fn), {}) or {}
        except (OSError, ValueError):
            continue
        for ent in doc.get("entities") or []:
            if not isinstance(ent, dict) or not ent.get("id"):
                continue
            attrs = {str(a.get("name")) for a in (ent.get("attributes") or []) if isinstance(a, dict) and a.get("name")}
            out.setdefault(str(ent["id"]), set()).update(attrs)
    return out


def load_action_defs(actions_dir=ACTIONS_DIR):
    """读取 actions/*.action.json，返回 (defs, load_errors)。"""
    defs, errors = [], []
    if not os.path.isdir(actions_dir):
        return defs, ["actions 目录不存在: %s" % actions_dir]
    for fn in sorted(os.listdir(actions_dir)):
        if not fn.endswith(".action.json"):
            continue
        p = os.path.join(actions_dir, fn)
        try:
            d = _load_json(p)
        except (OSError, ValueError) as e:
            errors.append("%s: JSON 无法解析: %s" % (fn, e))
            continue
        if not isinstance(d, dict):
            errors.append("%s: 顶层必须是对象" % fn)
            continue
        defs.append((fn, d))
    return defs, errors


def load_action_policy(path=None):
    p = path or os.path.join(CONFIG_DIR, "action_policy.json")
    return _load_json(p, {}) or {}


def validate_action_def(defn, schemas=None, policy=None, seen_ids=None):
    """校验单个行动定义，返回错误字符串列表（空 = 通过）。"""
    errors = []
    if not isinstance(defn, dict):
        return ["行动定义必须是 JSON 对象"]
    schemas = schemas if schemas is not None else _schema_entities()
    policy = policy if policy is not None else load_action_policy()
    seen_ids = seen_ids if seen_ids is not None else set()

    for f in REQUIRED_FIELDS:
        if f not in defn or defn.get(f) in (None, "", [], {}):
            errors.append("缺少必填字段: %s" % f)

    aid = str(defn.get("action_id") or "")
    if aid and not ACTION_ID_RE.match(aid):
        errors.append("action_id 格式非法（应为 domain.verb_noun）: %s" % aid)
    if aid and aid in seen_ids:
        errors.append("action_id 重复: %s" % aid)

    ver = str(defn.get("version") or "")
    if ver and not SEMVER_RE.match(ver):
        errors.append("version 必须语义化（x.y.z）: %s" % ver)

    tk = str(defn.get("target_kind") or "")
    if tk and tk not in schemas:
        errors.append("target_kind 未在对象类中找到: %s" % tk)
    attrs = schemas.get(tk, set()) if tk else set()
    for a in defn.get("target_attributes") or []:
        if a not in attrs:
            errors.append("target_attributes 引用了不存在的属性: %s.%s" % (tk, a))

    pre = defn.get("preconditions")
    if isinstance(pre, list):
        if not pre:
            errors.append("preconditions 不能为空")
        for i, cond in enumerate(pre):
            if not isinstance(cond, dict):
                errors.append("preconditions[%d] 必须是对象" % i)
                continue
            if cond.get("kind") == "decision" and cond.get("decision") not in KNOWN_DECISIONS:
                errors.append("preconditions[%d] 引用未知决策: %s" % (i, cond.get("decision")))
            if cond.get("attr") and cond.get("attr") not in attrs:
                errors.append("preconditions[%d] 引用不存在的属性: %s" % (i, cond.get("attr")))
    elif pre is not None:
        errors.append("preconditions 必须是列表")

    params = defn.get("params")
    if isinstance(params, dict):
        if not params:
            errors.append("params 不能为空")
        for name, spec in params.items():
            if not isinstance(spec, dict):
                errors.append("params.%s 必须是对象" % name)
                continue
            if spec.get("type") not in PARAM_TYPES:
                errors.append("params.%s.type 非法: %s" % (name, spec.get("type")))
            if "required" in spec and not isinstance(spec["required"], bool):
                errors.append("params.%s.required 必须是布尔值" % name)
    elif params is not None:
        errors.append("params 必须是对象")

    effects = defn.get("effects")
    if isinstance(effects, list):
        if not effects:
            errors.append("effects 不能为空")
        for i, eff in enumerate(effects):
            if not isinstance(eff, dict):
                errors.append("effects[%d] 必须是对象" % i)
                continue
            if eff.get("attr") and eff.get("attr") not in attrs:
                errors.append("effects[%d] 引用不存在的属性: %s" % (i, eff.get("attr")))
    elif effects is not None:
        errors.append("effects 必须是列表")

    scope = defn.get("impact_scope")
    if isinstance(scope, dict):
        for obj in scope.get("objects") or []:
            if obj not in schemas:
                errors.append("impact_scope 引用不存在的对象类: %s" % obj)
        if not isinstance(scope.get("tables"), list):
            errors.append("impact_scope.tables 必须是列表")
        if not isinstance(scope.get("write"), bool):
            errors.append("impact_scope.write 必须是布尔值")
    elif scope is not None:
        errors.append("impact_scope 必须是对象")

    ap = defn.get("approval_policy")
    if isinstance(ap, dict):
        cfg_rel = ap.get("config") or ""
        cfg_path = os.path.join(CODES_DIR, cfg_rel) if cfg_rel else ""
        cfg = _load_json(cfg_path, {}) if cfg_rel and os.path.exists(cfg_path) else None
        if cfg is None:
            errors.append("approval_policy.config 不存在: %s" % cfg_rel)
        else:
            akey = ap.get("key") or aid
            entry = (cfg.get("actions") or {}).get(akey)
            tkey = ap.get("threshold_key") or ""
            if not isinstance(entry, dict):
                errors.append("approval_policy 引用的配置项不存在: %s" % akey)
            elif tkey not in entry:
                errors.append("approval_policy.threshold_key 在配置中不存在: %s" % tkey)
        if ap.get("threshold_param") not in (params or {}):
            errors.append("approval_policy.threshold_param 未在 params 中声明: %s" % ap.get("threshold_param"))
    elif ap is not None:
        errors.append("approval_policy 必须是对象")

    dry = defn.get("dry_run")
    if isinstance(dry, dict):
        if dry.get("supported") is not True:
            errors.append("dry_run.supported 必须为 true")
        if dry.get("writes_business_tables") is not False:
            errors.append("dry_run.writes_business_tables 必须为 false")
    elif dry is not None:
        errors.append("dry_run 必须是对象")

    comp = defn.get("compensate")
    if isinstance(comp, dict):
        if not comp.get("mode"):
            errors.append("compensate.mode 不能为空")
    elif comp is not None:
        errors.append("compensate 必须是对象")

    audit = defn.get("audit")
    if isinstance(audit, dict):
        if audit.get("decision_record") is not True:
            errors.append("audit.decision_record 必须为 true")
        if audit.get("action_id") != aid:
            errors.append("audit.action_id 必须等于 action_id")
    elif audit is not None:
        errors.append("audit 必须是对象")

    return errors


def validate_all(actions_dir=ACTIONS_DIR, config_dir=CONFIG_DIR):
    schemas = _schema_entities(config_dir)
    policy = load_action_policy(os.path.join(config_dir, "action_policy.json"))
    defs, load_errors = load_action_defs(actions_dir)
    errors = list(load_errors)
    seen = {}
    out = []
    for fn, d in defs:
        aid = d.get("action_id")
        errs = validate_action_def(d, schemas=schemas, policy=policy, seen_ids=set(seen))
        if aid and aid in seen:
            errs.append("action_id 与 %s 重复: %s" % (seen[aid], aid))
        if aid and aid not in seen:
            seen[aid] = fn
        for e in errs:
            errors.append("%s: %s" % (fn, e))
        out.append({"file": fn, "action_id": aid, "version": d.get("version"), "errors": errs})
    return {
        "ok": not errors,
        "count": len(defs),
        "actions": out,
        "errors": errors,
    }


def _approval_required(action_id, params, policy=None):
    """按策略配置判断是否需要人工审批（阈值从配置读）。"""
    policy = policy if policy is not None else load_action_policy()
    entry = (policy.get("actions") or {}).get(action_id) or {}
    if entry.get("always_require_approval") is True:
        return True
    tk = entry.get("threshold_key")
    if not tk or tk not in entry:
        return True
    return True


def approval_threshold_met(action_id, params, policy=None):
    """阈值判定（供测试与建议展示）：阈值与参数比较结果。"""
    policy = policy if policy is not None else load_action_policy()
    entry = (policy.get("actions") or {}).get(action_id) or {}
    tk = entry.get("threshold_key")
    threshold = entry.get(tk) if tk else None
    if threshold is None:
        return False
    param_name = None
    for cand in ("reorder_qty", "score"):
        if cand in (params or {}):
            param_name = cand
            break
    if param_name is None:
        return False
    try:
        return float(params.get(param_name)) >= float(threshold)
    except (TypeError, ValueError):
        return False


class ActionRegistry:
    """行动定义层注册表：校验、建议包装、状态机与 dry-run。"""

    def __init__(self, actions_dir=ACTIONS_DIR, config_dir=CONFIG_DIR, audit_db=None, audit_chain=None):
        self.actions_dir = actions_dir
        self.config_dir = config_dir
        self.schemas = _schema_entities(config_dir)
        self.policy = load_action_policy(os.path.join(config_dir, "action_policy.json"))
        defs, load_errors = load_action_defs(actions_dir)
        if load_errors:
            raise ActionError("action_def_invalid", "行动定义无法加载", {"errors": load_errors})
        self.defs = {}
        errors = []
        for fn, d in defs:
            errs = validate_action_def(d, schemas=self.schemas, policy=self.policy, seen_ids=set(self.defs))
            if errs:
                errors.extend("%s: %s" % (fn, e) for e in errs)
            else:
                self.defs[d["action_id"]] = d
        if errors:
            raise ActionError("action_def_invalid", "行动定义校验失败", {"errors": errors})
        self.audit = audit_chain or AuditChain(
            audit_db or os.path.join(tempfile.gettempdir(), "factory_action_audit.db"))
        self.records = {}
        self._seq = 0

    # ── 辅助 ──────────────────────────────
    def _now(self):
        return datetime.now().astimezone().isoformat(timespec="seconds")

    def _get_def(self, action_id):
        if action_id not in self.defs:
            raise ActionError("action_unknown", "未登记的行动: %s" % action_id)
        return self.defs[action_id]

    def _get_record(self, record_id):
        if record_id not in self.records:
            raise ActionError("action_record_not_found", "行动记录不存在: %s" % record_id)
        return self.records[record_id]

    def _validate_params(self, defn, params):
        if not isinstance(params, dict):
            raise ActionError("action_params_invalid", "params 必须是对象")
        problems = []
        for name, spec in (defn.get("params") or {}).items():
            if spec.get("required") and name not in params:
                problems.append("缺少必填参数: %s" % name)
                continue
            if name not in params:
                continue
            val = params[name]
            t = spec.get("type")
            if t == "string" and not isinstance(val, str):
                problems.append("参数 %s 应为 string" % name)
            elif t == "integer" and (isinstance(val, bool) or not isinstance(val, int)):
                problems.append("参数 %s 应为 integer" % name)
            elif t == "number" and (isinstance(val, bool) or not isinstance(val, (int, float))):
                problems.append("参数 %s 应为 number" % name)
            elif t == "boolean" and not isinstance(val, bool):
                problems.append("参数 %s 应为 boolean" % name)
            elif t == "array" and not isinstance(val, list):
                problems.append("参数 %s 应为 array" % name)
            elif t == "object" and not isinstance(val, dict):
                problems.append("参数 %s 应为 object" % name)
        if problems:
            raise ActionError("action_params_invalid", "; ".join(problems), {"problems": problems})

    def _audit(self, rec, event, extra=None):
        payload = {
            "event": event,
            "record_id": rec["record_id"],
            "action_id": rec["action_id"],
            "status": rec["status"],
            "params": rec.get("params") or {},
        }
        if extra:
            payload.update(extra)
        return self.audit.record_decision(
            scenario=rec["action_id"],
            reasoning=json.dumps(payload, ensure_ascii=False, sort_keys=True),
            outcome=json.dumps({"status": rec["status"], "action_id": rec["action_id"]}, ensure_ascii=False),
            category="action",
            entities=[rec["action_id"]],
            metadata={"event": event, "record_id": rec["record_id"]},
            action_id=rec["action_id"],
        )

    def _transition(self, rec, to_status, event, extra=None):
        rec["status"] = to_status
        rec["updated_at"] = self._now()
        rec.setdefault("history", []).append({"status": to_status, "at": rec["updated_at"], "event": event})
        self._audit(rec, event, extra=extra)

    # ── 决策包装 ──────────────────────────────
    @staticmethod
    def _load_plugin(name):
        path = os.path.join(CODES_DIR, "plugins", name, "plugin.py")
        spec = importlib.util.spec_from_file_location("_fo_plugin_%s" % name, path)
        if spec is None or spec.loader is None:
            raise ActionError("plugin_unavailable", "决策插件无法加载: %s" % path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.Plugin()

    def _decision_result(self, action_id, params):
        """运行确定性决策插件，返回可 JSON 序列化结果；纯计算，不写业务表。"""
        if action_id == "inventory.replenish":
            plugin = self._load_plugin("inventory_decision")
            payload = {k: params.get(k) for k in ("sku", "stock", "safety_stock", "industry") if k in params}
            payload.setdefault("sku", "V01")
            payload.setdefault("stock", 0)
            payload.setdefault("safety_stock", plugin.SAFETY_STOCK)
            return plugin._inventory_decision(payload)
        if action_id == "maintenance.repair":
            plugin = self._load_plugin("maintenance_decision")
            if isinstance(params.get("devices"), list):
                return plugin._maintenance_decision(params)
            dev = {
                "device_id": params.get("id", ""),
                "device_name": params.get("name", ""),
                "status": params.get("status", ""),
                "priority": params.get("priority", "P3"),
                "recent_faults": params.get("recent_faults") or [],
                "spare_parts": params.get("spare_parts") or [],
            }
            if "score" in params:
                return {
                    "ok": True,
                    "count": 1,
                    "top": "%s(score=%s)" % (dev["device_name"], params.get("score")),
                    "decisions": [{
                        "id": dev["device_id"], "name": dev["device_name"],
                        "score": params.get("score"), "status": dev["status"],
                        "priority": dev["priority"], "action": params.get("action", "建议关注并预防性保养"),
                        "reasons": params.get("reasons") or [],
                    }],
                }
            return plugin._maintenance_decision({"devices": [dev]})
        raise ActionError("action_unknown", "未登记的行动: %s" % action_id)

    def suggest_from_decision(self, kind, params):
        """把决策插件结论包装成行动建议（proposed → validated，dry-run 不改台账）。"""
        params = params or {}
        kind = str(kind or "").strip().lower()
        if kind in ("inventory", "inventory_decision"):
            action_id = "inventory.replenish"
            raw = self._decision_result(action_id, params)
            decisions = raw.get("decisions") if isinstance(raw.get("decisions"), list) else [raw]
            out = []
            for d in decisions:
                p = {
                    "sku": d.get("sku", params.get("sku", "V01")),
                    "stock": int(d.get("stock", params.get("stock", 0))),
                    "safety_stock": int(d.get("safety_stock", params.get("safety_stock", 10))),
                    "reorder_qty": int(d.get("reorder_qty", 0)),
                    "industry": d.get("industry", params.get("industry", "unknown")),
                }
                rec = self.propose(action_id, p)
                rec = self.validate(rec["record_id"])
                rec["advice"] = d
                out.append(rec)
            return out
        if kind in ("maintenance", "maintenance_decision"):
            action_id = "maintenance.repair"
            raw = self._decision_result(action_id, params)
            decisions = raw.get("decisions") or []
            out = []
            for d in decisions:
                p = {
                    "id": d.get("id", ""),
                    "name": d.get("name", ""),
                    "score": float(d.get("score", 0)),
                    "status": d.get("status", ""),
                    "priority": d.get("priority", "P3"),
                    "action": d.get("action", ""),
                    "reasons": list(d.get("reasons") or []),
                }
                rec = self.propose(action_id, p)
                rec = self.validate(rec["record_id"])
                rec["advice"] = d
                out.append(rec)
            return out
        raise ActionError("decision_unknown", "未登记的决策类型: %s" % kind)

    # ── 状态机 ──────────────────────────────
    def propose(self, action_id, params, actor="human"):
        defn = self._get_def(action_id)
        self._validate_params(defn, params)
        self._seq += 1
        rec = {
            "record_id": "AR-%04d" % self._seq,
            "action_id": action_id,
            "version": defn.get("version"),
            "params": dict(params),
            "actor": actor or "human",
            "status": "proposed",
            "created_at": self._now(),
            "updated_at": self._now(),
            "history": [],
        }
        self.records[rec["record_id"]] = rec
        self._transition(rec, "proposed", "proposed")
        return self._copy(rec)

    def validate(self, record_id):
        rec = self._get_record(record_id)
        if rec["status"] != "proposed":
            raise ActionError("action_state_invalid", "只有 proposed 可进入 validated（当前 %s）" % rec["status"])
        self._validate_params(self._get_def(rec["action_id"]), rec["params"])
        self._transition(rec, "validated", "validated")
        return self._copy(rec)

    def dry_run(self, record_id):
        rec = self._get_record(record_id)
        if rec["status"] in ("executed", "audited", "closed", "reverted"):
            raise ActionError("action_dry_run_invalid", "已执行/已关闭的行动不能再 dry-run")
        result = self._decision_result(rec["action_id"], rec["params"])
        rec.setdefault("dry_runs", []).append({"at": self._now(), "result": result})
        self._audit(rec, "dry_run", extra={"result": result})
        return {
            "ok": True,
            "dry_run": True,
            "record_id": rec["record_id"],
            "action_id": rec["action_id"],
            "status": rec["status"],
            "approval_required": _approval_required(rec["action_id"], rec["params"], self.policy),
            "result": result,
            "writes_business_tables": False,
        }

    def approve(self, record_id, approver="human"):
        rec = self._get_record(record_id)
        if rec["status"] != "validated":
            raise ActionError("action_state_invalid", "只有 validated 可进入 approved（当前 %s）" % rec["status"])
        rec["approved_by"] = approver or "human"
        rec["approved_at"] = self._now()
        self._transition(rec, "approved", "approved", extra={"approved_by": rec["approved_by"]})
        return self._copy(rec)

    def execute(self, record_id, actor="human"):
        rec = self._get_record(record_id)
        if rec["status"] != "approved":
            raise ActionError(
                "action_not_approved",
                "未审批的动作不能执行（当前状态 %s）" % rec["status"],
                {"status": rec["status"], "record_id": record_id},
            )
        result = self._decision_result(rec["action_id"], rec["params"])
        rec["executed_by"] = actor or "human"
        rec["executed_at"] = self._now()
        self._transition(rec, "executed", "executed", extra={"result": result})
        return self._copy(rec)

    def mark_audited(self, record_id, auditor="human"):
        rec = self._get_record(record_id)
        if rec["status"] != "executed":
            raise ActionError("action_state_invalid", "只有 executed 可进入 audited（当前 %s）" % rec["status"])
        rec["audited_by"] = auditor or "human"
        self._transition(rec, "audited", "audited", extra={"audited_by": rec["audited_by"]})
        return self._copy(rec)

    def close(self, record_id, actor="human"):
        rec = self._get_record(record_id)
        if rec["status"] != "audited":
            raise ActionError("action_state_invalid", "只有 audited 可进入 closed（当前 %s）" % rec["status"])
        self._transition(rec, "closed", "closed", extra={"closed_by": actor or "human"})
        return self._copy(rec)

    def revert(self, record_id, reason=""):
        rec = self._get_record(record_id)
        if rec["status"] not in ("executed", "audited", "closed"):
            raise ActionError("action_state_invalid", "当前状态不可 revert: %s" % rec["status"])
        self._transition(rec, "reverted", "reverted", extra={"reason": reason or ""})
        return self._copy(rec)

    @staticmethod
    def _copy(rec):
        out = dict(rec)
        out["params"] = dict(rec.get("params") or {})
        out["history"] = list(rec.get("history") or [])
        return out


def _cli(argv=None):
    ap = argparse.ArgumentParser(description="行动定义层注册表（校验/建议/dry-run）")
    ap.add_argument("--validate", action="store_true", help="校验 actions/*.action.json 与引用对象/属性")
    ap.add_argument("--decision", choices=["inventory", "maintenance", "inventory_decision", "maintenance_decision"])
    ap.add_argument("--action", help="直接对某个 action_id 做 dry-run")
    ap.add_argument("--dry", action="store_true", help="仅 dry-run（不审批、不执行、不写业务表）")
    ap.add_argument("--params", default="{}", help="JSON 参数对象")
    ap.add_argument("--audit-db", default=None, help="可选审计账本路径（默认临时库）")
    args = ap.parse_args(argv)

    if args.validate:
        rep = validate_all()
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["ok"] else 1

    try:
        params = json.loads(args.params)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": {"code": "params_not_json", "message": str(e)}}, ensure_ascii=False))
        return 2

    if args.decision:
        reg = ActionRegistry(audit_db=args.audit_db)
        recs = reg.suggest_from_decision(args.decision, params)
        results = [reg.dry_run(r["record_id"]) for r in recs]
        print(json.dumps({"ok": True, "decision": args.decision, "count": len(recs), "dry_runs": results},
                         ensure_ascii=False, indent=2))
        return 0

    if args.action:
        try:
            reg = ActionRegistry(audit_db=args.audit_db)
            rec = reg.propose(args.action, params)
            rec = reg.validate(rec["record_id"])
            results = {"ok": True, "dry_run_requested": bool(args.dry),
                       "action_id": args.action,
                       "record": rec, "dry_run": reg.dry_run(rec["record_id"])}
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 0
        except ActionError as e:
            print(json.dumps({"ok": False, "error": e.to_dict()}, ensure_ascii=False, indent=2))
            return 1

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
