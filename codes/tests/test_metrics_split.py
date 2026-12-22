# -*- coding: utf-8 -*-
"""test_metrics_split.py — P2 口径拆分 / 运行期依赖 / validate_only pytest。"""
import json
import os
import sys

_CODES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CODES not in sys.path:
    sys.path.insert(0, _CODES)

import dict_asset  # noqa: E402
import lexicon  # noqa: E402
import metric_lexicon as ml  # noqa: E402


def test_metrics_fields_and_dependency_check():
    metrics, errors, sources = ml.load_metric_defs()
    assert not errors
    assert len(metrics) == 4
    for m in metrics:
        assert m.get("owner") and m.get("version") and m.get("valid_examples")
        assert m.get("value_domain", {}).get("type")
    rep = ml.check_runtime_dependencies()
    assert rep["ok"] is True, rep["issues"]
    assert rep["checked"] == 4
    graph = rep["dependency_graph"]
    assert "equipment_count" in graph
    assert "raw_material_count" in graph


def test_runtime_dependency_check_strict_grades(tmp_path):
    mdir = tmp_path / "metrics"
    mdir.mkdir()
    (mdir / "bad.json").write_text(json.dumps({
        "lexicon": "factory", "version": "1.0.0", "owner": "test",
        "metrics": [{
            "metric_id": "bad_metric", "title": "坏口径", "caliber": "测试",
            "value_domain": {"type": "integer"}, "owner": "测试员", "version": "1.0.0",
            "valid_examples": ["坏口径多少"],
            "depends_on": {"classes": ["Equipment"], "views": ["valve_equipment"],
                           "operators": ["no_such_op"], "metrics": [], "mcp": ["ask"]},
        }],
    }, ensure_ascii=False), encoding="utf-8")
    lax = ml.check_runtime_dependencies(metrics_dir=str(mdir), strict=False)
    assert lax["ok"] is True
    assert any(i["kind"] == "operators" and i["ref"] == "no_such_op" and i["severity"] == "warn"
               for i in lax["issues"])
    strict = ml.check_runtime_dependencies(metrics_dir=str(mdir), strict=True)
    assert strict["ok"] is False
    assert any(i["kind"] == "operators" and i["severity"] == "error" for i in strict["issues"])


def test_dual_read_legacy_compatible_and_metrics_present():
    out = lexicon.load_dual_lexicon()
    assert out["legacy_exists"] is True
    assert out["legacy_keys"], "存量 lexicon_factory.json 应被兼容读取"
    assert len(out["metrics"]) == 4
    assert out["conflicts"] == []
    # 老查询接口仍可用，问答主链不回归
    assert isinstance(lexicon.get_synonym_groups(), dict)
    assert isinstance(lexicon.get_entity_cn2uri(), dict)


def test_validate_only_does_not_write_then_save_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(dict_asset, "CONFIG_DIR", str(tmp_path))
    target = tmp_path / "lexicon_test.json"
    base = {"synonym_map": {"旧词": ["old"]}}
    target.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    incoming = tmp_path / "incoming.json"
    incoming.write_text(json.dumps({"synonym_map": {"新词": ["new"], "旧词": ["changed"]}},
                                   ensure_ascii=False), encoding="utf-8")

    pre = dict_asset.import_lexicon("test", str(incoming), validate_only=True)
    assert pre["ok"] is True, pre
    assert pre["validate_only"] is True and pre["wrote"] is False
    assert json.loads(target.read_text(encoding="utf-8")) == base
    assert pre["conflicts"] and pre["dependency_graph"]

    dry = dict_asset.import_lexicon("test", str(incoming), dry_run=True)
    assert dry["wrote"] is False
    assert json.loads(target.read_text(encoding="utf-8")) == base

    saved = dict_asset.import_lexicon("test", str(incoming), dry_run=False)
    assert saved["wrote"] is True
    doc = json.loads(target.read_text(encoding="utf-8"))
    assert doc["synonym_map"]["新词"] == ["new"]
    assert doc["synonym_map"]["旧词"] == ["old"]
