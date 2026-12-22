#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""metric_lexicon.py — P2 口径拆分与运行期依赖检查。

职责：
  * 读取 codes/config/metrics/*.json，校验每条口径的 owner / version / valid_examples / value_domain；
  * 依赖图 metric_id -> depends_on（classes/views/operators/metrics/mcp）；
  * 运行期依赖检查：对象类、数据视图(CSV 表)、算子、指标、MCP 五类，strict_mode 分级配置；
  * CLI：python metric_lexicon.py --check [--strict] [--json]

不写业务表、不改问答主链。
"""
import argparse
import json
import os
import re
import sys

CODES_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(CODES_DIR, "config")
METRICS_DIR = os.path.join(CONFIG_DIR, "metrics")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
REQUIRED_METRIC_FIELDS = ("metric_id", "title", "caliber", "value_domain",
                          "owner", "version", "valid_examples")


def _load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def validate_metric(metric):
    """校验单条口径定义，返回错误列表。"""
    errs = []
    if not isinstance(metric, dict):
        return ["口径定义必须是对象"]
    for f in REQUIRED_METRIC_FIELDS:
        if metric.get(f) in (None, "", [], {}):
            errs.append("缺少字段 %s" % f)
    mid = str(metric.get("metric_id") or "")
    if mid and not re.match(r"^[a-z][a-z0-9_]*$", mid):
        errs.append("metric_id 非法: %s" % mid)
    ver = str(metric.get("version") or "")
    if ver and not SEMVER_RE.match(ver):
        errs.append("version 必须语义化: %s" % ver)
    ex = metric.get("valid_examples")
    if not isinstance(ex, list) or not all(isinstance(x, str) and x.strip() for x in ex):
        errs.append("valid_examples 必须是非空字符串列表")
    vd = metric.get("value_domain")
    if not isinstance(vd, dict) or not vd.get("type"):
        errs.append("value_domain 必须含 type")
    dep = metric.get("depends_on")
    if not isinstance(dep, dict):
        errs.append("depends_on 必须是对象")
    else:
        for k in ("classes", "views", "operators", "metrics", "mcp"):
            if k in dep and not isinstance(dep[k], list):
                errs.append("depends_on.%s 必须是列表" % k)
    return errs


def load_metric_defs(metrics_dir=None):
    """读取 metrics/*.json，返回 (metrics, errors, sources)。"""
    mdir = metrics_dir or METRICS_DIR
    metrics, errors, sources = [], [], []
    if not os.path.isdir(mdir):
        return metrics, ["metrics 目录不存在: %s" % mdir], sources
    seen = {}
    for fn in sorted(os.listdir(mdir)):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(mdir, fn)
        sources.append(fn)
        try:
            doc = _load_json(p)
        except (OSError, ValueError) as e:
            errors.append("%s: 无法解析: %s" % (fn, e))
            continue
        if not isinstance(doc, dict):
            errors.append("%s: 顶层必须是对象" % fn)
            continue
        for i, m in enumerate(doc.get("metrics") or []):
            errs = validate_metric(m)
            if isinstance(m, dict):
                mid = m.get("metric_id")
                if mid and mid in seen:
                    errs.append("metric_id 与 %s 重复: %s" % (seen[mid], mid))
                elif mid:
                    seen[mid] = fn
                m = dict(m)
                m["_source"] = fn
            for e in errs:
                errors.append("%s[%d]: %s" % (fn, i, e))
            metrics.append(m)
    return metrics, errors, sources


def dependency_graph(metrics_dir=None):
    metrics, errors, _sources = load_metric_defs(metrics_dir)
    graph = {}
    for m in metrics:
        if isinstance(m, dict) and m.get("metric_id"):
            graph[m["metric_id"]] = m.get("depends_on") or {}
    return {"ok": not errors, "metrics": len(metrics), "graph": graph, "errors": errors}


def _schema_info(codes_dir):
    classes, tables = set(), set()
    cfg = os.path.join(codes_dir, "config")
    if os.path.isdir(cfg):
        for fn in sorted(os.listdir(cfg)):
            if not (fn.startswith("ontology_schema") and fn.endswith(".json")):
                continue
            try:
                doc = _load_json(os.path.join(cfg, fn), {}) or {}
            except (OSError, ValueError):
                continue
            for ent in doc.get("entities") or []:
                if not isinstance(ent, dict):
                    continue
                if ent.get("id"):
                    classes.add(str(ent["id"]))
                if ent.get("table"):
                    tables.add(str(ent["table"]))
    # 实际数据视图（CSV 文件基名）也视为可用视图
    for fn in os.listdir(codes_dir) if os.path.isdir(codes_dir) else []:
        if fn.startswith("data_"):
            d = os.path.join(codes_dir, fn)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.endswith(".csv"):
                        tables.add(f[:-4])
    return classes, tables


def load_dependency_config(config_path=None):
    p = config_path or os.path.join(CONFIG_DIR, "dependency_check.json")
    return _load_json(p, {}) or {}


def check_runtime_dependencies(metrics_dir=None, codes_dir=None, strict=False, config_path=None):
    """运行期依赖检查：classes/views/operators/metrics/mcp，strict_mode 分级。"""
    codes_dir = codes_dir or CODES_DIR
    metrics, errors, _sources = load_metric_defs(metrics_dir)
    cfg = load_dependency_config(config_path)
    sm = cfg.get("strict_mode") or {}
    by_kind = sm.get("by_kind") or {}
    default_level = str(sm.get("default") or "warn")

    allowed_ops = set(cfg.get("allowed_operators") or [])
    allowed_mcp = set(cfg.get("allowed_mcp") or [])
    classes, tables = _schema_info(codes_dir)
    metric_ids = {m.get("metric_id") for m in metrics if isinstance(m, dict) and m.get("metric_id")}
    issues = []

    def add(kind, ref, message, metric_id=""):
        lvl = "error" if strict else str(by_kind.get(kind) or default_level or "warn")
        if lvl not in ("error", "warn"):
            lvl = "warn"
        issues.append({"kind": kind, "ref": ref, "metric_id": metric_id,
                       "severity": lvl, "message": message})

    for m in metrics:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("metric_id") or "")
        dep = m.get("depends_on") or {}
        for c in dep.get("classes") or []:
            if c not in classes:
                add("classes", c, "对象类不存在: %s" % c, mid)
        for v in dep.get("views") or []:
            if v not in tables:
                add("views", v, "数据视图不存在: %s" % v, mid)
        for op in dep.get("operators") or []:
            if op not in allowed_ops:
                add("operators", op, "未登记算子: %s" % op, mid)
        for ref in dep.get("metrics") or []:
            if ref not in metric_ids:
                add("metrics", ref, "依赖指标不存在: %s" % ref, mid)
        for mcp in dep.get("mcp") or []:
            if mcp not in allowed_mcp:
                add("mcp", mcp, "未登记 MCP 工具: %s" % mcp, mid)

    for e in errors:
        issues.append({"kind": "metrics", "ref": "", "metric_id": "",
                       "severity": "error", "message": e})
    hard = [i for i in issues if i["severity"] == "error"]
    return {
        "ok": not hard,
        "strict": bool(strict),
        "strict_mode": sm,
        "checked": len(metrics),
        "issues": issues,
        "dependency_graph": dependency_graph(metrics_dir)["graph"],
    }


def _cli(argv=None):
    ap = argparse.ArgumentParser(description="P2 口径与运行期依赖检查")
    ap.add_argument("--check", action="store_true", help="运行依赖检查")
    ap.add_argument("--strict", action="store_true", help="全部依赖按 error 处理")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    if args.check:
        rep = check_runtime_dependencies(strict=args.strict)
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print("依赖检查: %s（口径 %d 条，问题 %d 条，strict=%s）" % (
                "PASS" if rep["ok"] else "FAIL", rep["checked"], len(rep["issues"]), rep["strict"]))
            for i in rep["issues"]:
                print("  [%s] %s %s: %s" % (i["severity"], i["kind"], i["ref"], i["message"]))
        return 0 if rep["ok"] else 1
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
