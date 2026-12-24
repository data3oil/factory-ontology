# factory-ontology v0.6.3 发布说明（本地草稿）

发布日期：2026-12-22
标签：`v0.6.3`（本地）
定位：行动定义层 / 对象边界门禁 / 口径拆分与预检 / 资产发布协议收口；本文件为本地 GitHub Release 草稿，未推送远端。

## 亮点

- **P0 行动定义层（旁路）**：新增 `codes/actions/*.action.json` 与 `codes/action_registry.py`；审批阈值来自 `codes/config/action_policy.json`；四项建议包装、统一状态机、未审批拒绝（`action_not_approved`）、dry-run 不写业务表、审计条带 `action_id`；字段映射见 `docs/行动定义层字段映射-20261222.md`。
- **P1 对象边界门禁（warn）**：`ontology_check.py` 新增 `_check_object_boundary()`；规则配置化；存量扫描 67 个误升格候选，清单 `docs/对象边界误升格候选清单-20261222.md`；67 条已逐条裁定，门禁固定 warn，不转 strict。
- **P2 口径拆分与预检**：新增 `codes/config/metrics/*.json`（owner/version/valid_examples/value_domain）；`lexicon.py` 双读兼容；`metric_lexicon.py` 运行期依赖检查（strict_mode 分级）；`dict_asset --validate-only` 不写库；`action_registry --dry`；`pre_push_scan.py --validate-only`；新旧样例记录 `docs/口径拆分样例对照-20261222.md`。
- **P3 发布协议与行动 Trace**：每版资产落 `manifest.json` + `RELEASE_NOTES.md`（依赖 action / ontology 版本 / 撤回记录）；`evidence_chain.py` 只追加 `action_id` 与 `trace`；说明 `docs/发布协议与行动Trace-20261222.md`。
- **知识库**：新增人工智能与软件企业示例知识库（`ai_software`）。

## 验证记录

- `python -m pytest codes/tests -q`：290 passed, 2 skipped
- `python codes/ontology_check.py --no-build`：退出 0（对象边界 warn）
- `python scripts/verify_evidence_chain.py`：PASS
- `python scripts/pre_push_scan.py`：PASS
- `python codes/action_registry.py --validate`：ok=true
- `python codes/metric_lexicon.py --check`：ok=true（4 条口径、0 问题）

## 兼容与边界

- 行动定义层是旁路建议层，未改问答主链、未接基座写入审批；不换 React/TypeScript/Vite、Hydra、K8s、付费门控，不重造 evidence_chain 与审计链。
- P1 门禁处于 warn 档，候选清单待人工逐条裁定。
- 本发布说明与标签仅留本地；远端推送按后续安排逐项进行。
