# README 分节：架构与数据

> 2026-12-15 README 瘦身时从 `README.md` 移出的长节。[返回 README](../README.md)

## 架构

```
data_loader → schema_ontology（schema 驱动统一建模 + suggest_schema 自动推断）[本体认知原子底座]
            → ontology_qa_v3（规则引擎，确定性优先）
            + axiom_service + axiom_reason（公理集 + 前向链推理机，跨表关系带依据）
            + logical_qa（逻辑推理桥）
            + graph_rag（本体引导 GraphRAG 兜底）
            + bm25_retrieval + vector_retrieval（向量混合检索兜底）[rag 原子]
            + event_bus（数据变更事件）[事件原子]
            → api_server（REST API）+ web（Svelte5 前端）
```

分层：交付层（Web/APP/语音/管理后台）→ API 层（FastAPI，原子对外暴露的编排入口）→ 原子层（本体认知原子：建模 + 公理推理 + 确定性规则问答；rag 原子：GraphRAG + 混合检索；事件原子：数据事件模型）→ 本体层（本体图 + 公理集 + 词典外置）→ 数据层（多格式）→ 模型层（云端 DeepSeek / 本地 Ollama 可切换）。

**原子化边界**：本仓库是开源算法原子层，认知/rag/事件原子通过 REST 端点向外暴露，可被闭源侧编排器按需组合调度；数据全在工厂本地流转，不出厂。

### 核心组件

| 模块 | 作用 |
|------|------|
| `core/base_agent.py` + `agents/` | **本体认知原子底座**：原子智能体统一接口 + 问答/词典/评测原子（query/lexicon/eval_agent） |
| `data_loader.py` | 统一读取 CSV/JSON/SQLite/Excel |
| `schema_ontology.py` | schema 驱动统一建模：属性语义角色、类型体系、validate/traverse/build_graph、suggest_schema 自动推断、to_nt |
| `ontology_qa_v3.py` | 规则问答引擎（词典驱动，确定性，零 token） |
| `axiom_reason.py` | **小型推理机**：RDFS 继承 / domain-range / 属性链 / 单值 / 不相交 / 业务规则，半朴素前向链跑到不动点，零依赖，每条新事实带 justification |
| `axiom_service.py` | 公理集四件事：按跨行业种子 `generate` / 结构校验后 `save` / `run` 推理落盘 / `answer` 接问答 |
| `config/axioms/` | `_seed.json`（角色种子）+ 各库 `<kb>.json`（人可改的公理集，前端改的就是它） |
| `routes/` | 按域拆分的路由族（`axiom_routes.py` 等 **12 族**），`api_server.py` 只做装配 |
| `logical_qa.py` | 逻辑推理桥：LLM 转逻辑查询后确定性执行 |
| `knowledge/`（ingest/embed/store/rag）| **rag 原子**：文档切块、embedding、入库、检索 |
| `graph_rag.py` | 本体引导 GraphRAG：建图、同义词扩展、种子定位、子图检索、LLM 生成 |
| `bm25_retrieval.py` / `vector_retrieval.py` | 向量混合检索：BM25 稀疏 + 本地向量语义，RRF 融合 |
| `event_bus.py` | **事件原子**：数据变更领域事件模型 + 订阅/发布，供闭源侧监听响应 |
| `evidence_chain.py` | 证据链判定层（2026-11-28，默认关）：纯规则、零模型，从已封口信封推导「哪些证据构成答案链」，输出 `advisory.evidence_chain`（accepted/escalated + 理由），**不改 hit/answer/evidence**。设 `FACTORY_EVIDENCE_CHAIN=1` 启用，未启用时整段 no-op |
| `api_server.py` | REST API：问答、正/反向溯源、扫码、统计、管理、知识库/评测/资产契约端点 |
| `web/` | Svelte5 前端：CSV 上传 → 建模 → 问答 → 证据溯源 → 知识图谱/分析看板 |

周边能力（2.x 时代沉淀，保留可用）：`csv_to_owl.py`/`multi_table.py`（无 schema 的单表/多表建本体兼容路径）、`evidence.py`（证据提取）、`mcp_server.py`（MCP server，AI agent 可调用）、`voice_assistant.py`（语音助手）、`data_import.py`/`data_quality.py`/`monitor.py`（数据接入/质量校验/看门狗）、`new_kb.py`（新知识库骨架）、`agents/lexicon_agent.py`（自动词典生成）、`config/`（模型配置 + 词典 + schema + 多租户/SSO 配置）。

> `graph_store.py`（SQLite 图持久化）曾在「代码极简化」重构中移除，2026-11-20 已恢复并优化。`docs/规模化.md` 记着 5 万实体（25 万三元组）实测：解析 `.nt` 1.10s、落库 2.78s、加载 3.89s；加载仍慢于直接解析，小库继续走内存图。复跑 `python scripts/bench_graph_store.py --n 50000`。20 万实体本机未跑完，脚本支持 `--n 200000`。

商业化鉴权与自助建模（v0.4.0）：`tenant.py`（多租户解析 + 请求级租户上下文）、`db_dialect.py`/`db_loader.py`（行级隔离单点，缺租户 fail-closed）、`token_guard.py`（令牌吊销 / 刷新轮替 / 限速状态层）、`sso.py`（SSO/OIDC-JWT 适配器，LDAP 为接口占位）、`audit_chain.py`（哈希链审计账本，带 tenant）、`schema_ontology.py` 的类层次 / 定义 / 具名子类派生内核、`config/tenants.json` + `config/sso.example.json`（配置样例，真实配置 gitignore）。

自检脚本：`scripts/run_all_gates.py`（一把跑全部门，可给 CI 复用）、`scripts/check_boundary.py`（开源边界：甲方痕迹 / 依赖合规）、`scripts/check_chainbreak.py`（前后端断链审计），以及各能力对应的 `scripts/verify_*.py`（多租户 / 严格鉴权 / 令牌与限速 / SSO / 自助建模浏览 / 建模质量与合规）。

### 生态插件（第三方扩展）

不改主程序，第三方即可通过「插件」为系统新增能力。插件 = 一个目录（`manifest.json` + 入口模块），按 `load → register → run → unload` 生命周期被调度；扩展点注册表统一管理四类能力：`decision`（决策规则）/ `data_source`（数据源）/ `push`（推送通道）/ `template`（模板渲染）。核心框架纯标准库零依赖，可完全离线。

```bash
cd codes
python run.py plugin list                       # 列出插件（可加类型过滤）
python run.py plugin run example_decision '{"records":[{"device_id":"D001","air_temperature":302,"tool_wear":205,"rotational_speed":980}]}'
python run.py plugin ext decision maintenance_priority '{"records":[...]}'   # 调已登记扩展点
python run.py plugin install /path/to/my_plugin[.zip] [--name 别名] [--force] # 安装
python run.py plugin remove my_plugin           # 移除
```

内置插件 `codes/plugins/example_decision/`：按温度/磨损/转速阈值输出设备维护优先级。第三方开发指南见 `docs/插件框架.md`。

另有两个治理/决策能力：
- `maintenance_decision`（内置决策插件）：预测性维护与优先检修。综合设备当前状态、近期故障史（按严重度加权）、保养周期/逾期/临近、所用关键备件缺货，输出确定性检修优先级清单，纯规则零 LLM。`python run.py plugin run maintenance_decision '<JSON>'`
- `schema_contract`（开发期契约工具）：schema 当代码管。改 `config/ontology_schema.json` 前比对上一版，删实体/关系/字段/收紧必填判为破坏性（exit 1 拦截），新增判为兼容放行，防改类型牵一发动全身。`python codes/schema_contract.py <当前schema> <上一版>`

### 架构图

![系统级架构设计](diagrams/architecture.svg)
![数据走向逻辑](diagrams/dataflow.svg)


## 数据

### UCI AI4I 预测性维护（公开数据集）

1 万行真实制造设备传感器数据，14 列。建模时属性中文名与查询词典由 `_build_lexicon` 自动生成。覆盖数量/极值/范围/统计/组合/过滤计数全类型提问，benchmark 61/61 = 100%。

### 阀门厂（合成数据）

`data_valve/` 为合成数据，但字段特征取自真实行业标准：GB/T 32808 阀门型号编码（Z41H-16C、Q641F-40P）、材料牌号（WCB/CF8/CF8M/304）、API 598 试压矩阵（壳体/密封压力、保压、泄漏率气泡/min）、设备传感器（振动/温度/电流）。用于验证“换领域即用”与检索容错。多表 schema 建模实测：8 张表 → 1065 行 N-Triples（142 节点 / 173 边）。

```bash
cd codes
python valve_demo.py
```

实测输出（v0.3.1，规则部分确定性可复现，数字仍同口径可用）：

```
规则问答:  一共有多少个阀门 → 一共有 8 条记录
          价格最贵的阀门 → 最大价格的记录: 对夹蝶阀 D371X-10（价格=2560.0）
逻辑桥:    有多少种球阀 → 符合条件的有 2 条
反向溯源:  不合格原料 R007螺栓 → 受影响批次 → 产品（召回场景成立）
benchmark: 9/9 = 100%
```

同义词容错实测：问“不锈钢”，检索命中 CF8 产品 P004/P003 及多批含 304/CF8 牌号的原材料。

### 食品溯源（合成数据）

`data_food/` 为合成数据（6 张表），用于正/反向溯源：原料 → 批次 → 产品，质量召回场景。它也是公理集的第二个验证行业：同一份种子在这个库上生成 23 条公理，`produces⁻ → belongsToBatch⁻ → usesRawMaterial` 三跳推出 22 条用料关系。


## Web 前端

`web/` 是 Svelte5 + Vite 的完整应用，浅色工业风。CSV 上传 → 本体建模 → 自然语言问答 → 知识图谱结构图 → 分析看板，全流程可视化。前端展示证据溯源（答案为什么是这个数）、结构化答案、迷你 KPI 卡片、诊断式看板，logo 区显示代码版本。另含**本体自演进面板**：待确认候选（每条可选归属类）、确认/拒绝、历史与回退（版本号、已拒绝数、「回退到上一版」），以及**公理与推理面板**：改公理集、跑推理、试问（`AxiomPanel.svelte`）。

```bash
cd web
npm install
npm run build
npm start            # http://localhost:3001
```


## 模型配置

`codes/config/model_config.json` 统一管理，`active` 切换：

```json
{
  "active": "cloud",
  "models": {
    "local": { "type": "ollama", "base_url": "http://127.0.0.1:11434/api/generate",
               "model": "writer-agent:latest", "api_key": "" },
    "cloud": { "type": "openai", "base_url": "https://api.deepseek.com/v1",
               "model": "deepseek-chat", "api_key": "" }
  },
  "embedding": { "type": "ollama", "base_url": "http://127.0.0.1:11434",
                 "model": "nomic-embed-text", "api_key": "" }
}
```

（省略各模型的 `name` 与顶层 `_comment`，其余字段与仓库文件一致；`active` 合法值为 `local` / `cloud`。）

规则能答的走规则（省 token、快、准、可复现），规则未命中才走 LLM。本地 Ollama 可全离线运行，数据不出厂。

**如何填 `api_key`**：
- **云端（`cloud`/DeepSeek）**：直接在 `api_key` 字段填入密钥；留空时自动尝试环境变量 `DEEPSEEK_API_KEY` 或 `ZHIPU_API_KEY`（`export DEEPSEEK_API_KEY=sk-xxx`）。两者都没有时，云端调用明确返回 `[模型错误] 云端模型未配置 API Key`，不会静默失败。
- **本地（`local`/Ollama）**：无需 key，`api_key` 保持空即可。
- **切换模型**：改 `active` 字段，或用环境变量 `FOOD_MODEL` 覆盖（如 `FOOD_MODEL=cloud`）。
