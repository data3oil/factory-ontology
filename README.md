# factory-ontology

**CSV 台账进，带证据的答案出。** 工厂本体驱动的确定性数据问答框架：把结构化台账变成可自然语言提问的知识图谱，规则引擎给确定答案，每个答案对得上原始记录。

当前版本 v0.6.3 · [CI](https://github.com/data3oil/factory-ontology/actions) · Apache-2.0 · [变更记录](CHANGELOG.md)

**装了就能用**：`pip install factory-ontology` · **30 秒上手**：`cd codes && python run.py setup-schema data_valve config/ontology_schema.json valve && python run.py ask "有多少台设备"`

**它能帮你解决**：数据看不懂（业务人员直接问，不写 SQL）· 答案可溯源（每条带证据，不靠模型编）· 数据不出厂（本地建模本地问答）· 换行业快（换词典/schema/公理集，代码不动）

## 30 秒上手

用随仓库的阀门台账 `data_valve/`，一条命令建模，然后自然语言问数据：

```bash
cd codes
python run.py setup-schema data_valve config/ontology_schema.json valve
# ✅ 本体: 1065 行 N-Triples | 图 142 节点/173 边 | 词典 72 个属性名

python run.py ask "一共有多少种阀门产品"
# 共有 6 种类型

python run.py ask "质检单 Q001 检测的是哪个批次"
# Q001 的质检批次是 B007
```

台账变成能对话的图谱，每个答案都能对上原始记录。四段完整实跑输出（含公理推理）见[真实输出全文](docs/README-建模与运维.md#看看它跑起来的样子真实输出)。

不想 clone 仓库，也可 `pip install factory-ontology`，然后 `factory-ontology ask "..."`；config 与示例数据随包安装，换目录即可跑（CI 的 `packaging` job 每次都验这件事）。REST API / LLM 兜底等可选能力走 extras：`pip install "factory-ontology[all]"`，核心路径仍零依赖。

## 目录

- [30 秒上手](#30-秒上手)
- [外部题集实测榜单](docs/落地页-外部题集榜单.md)：99 题逐库数字 + 8 个误答题公开挑战
- [REST API](#rest-api)
- [MCP：让 Agent 直接连上工厂知识库](#mcp让-agent-直接连上工厂知识库)
- [实测数据](#实测数据)
- [评测基线与自检门](#评测基线与自检门)
- [一键启动](#一键启动)
- [文档](#文档)
- [贡献指南](#贡献指南)
- [版本](#版本)
- [开源与闭源边界](#开源与闭源开源算法原子层--闭源编排层)
- [诚实边界](#诚实边界)
- [谁在用](#谁在用)
- [谁在维护](#谁在维护)

**原理与上手细节**（README 瘦身时移至 docs/）：
- [理念与方法：本体是什么、解决什么问题、与主流区别、检索降级链、落地路线、设计原则](docs/README-理念与方法.md)
- [建模与运维：完整实跑输出、公理集与推理机、本体自演进、快速开始、词典与核心概念](docs/README-建模与运维.md)
- [架构与数据：系统架构、数据集、Web 前端、模型配置](docs/README-架构与数据.md)

## REST API

```bash
cd codes && pip install fastapi uvicorn
python api_server.py          # http://localhost:8000
```

| 端点 | 说明 |
|------|------|
| `POST /api/ask` | 自然语言问答（规则引擎 → 公理推理机 → 逻辑桥 → GraphRAG → 混合检索） |
| `GET /api/axioms?kb=valve` | 取该库公理集（文件不存在时按跨行业种子生成一份，返回 `generated:true`） |
| `PUT /api/axioms` | 保存公理集：结构不合规直接 **400**（不写半成品），保存前自动备份 |
| `POST /api/axioms/seed` | 按种子重新生成该库公理集（覆盖前先备份） |
| `POST /api/axioms/reason` | 跑一次推理，返回新增条数、各公理贡献、端点不符、带依据的推导样例 |
| `GET /api/trace/forward?batch=B001` | 正向溯源：批次 → 产品 + 原料 |
| `GET /api/trace/reverse?raw=R007` | 反向溯源：原料 → 受影响批次 → 产品 |
| `GET /api/scan?code=***` | 扫码溯源 |
| `GET /api/stats` | 知识库统计 |
| `POST /api/admin/rebuild` | 接新数据后强制重建本体（需 admin Key） |
| `POST /api/admin/doc/ingest?kb=valve` | 上传 PDF/DOCX/TXT/MD，解析切块入该库知识库；随后 `/api/ask` 的 doc 分支可检索到原文（需 admin Key） |
| `GET /api/admin/doc/list?kb=valve` | 列出该库已入库文档（需 admin Key） |
| `GET /api/admin/audit` | 审计日志查询 |
| `GET /metrics` | 请求计数指标 |
| `GET /api/ontology/evolve/pending` | 本体自演进：待确认候选（只读，不改词典） |
| `POST /api/ontology/evolve/confirm` | 人拍板：候选并入词典 + 本体新增演化节点（版本+1 + 审计 + 快照） |
| `POST /api/ontology/evolve/reject` | 拒绝候选（记住不再提，不进词典） |
| `POST /api/ontology/evolve/rollback` | 回退到某版本：词典与演化节点一起回退（默认上一版） |
| `GET /api/ontology/evolve/history` | 版本 / 快照 / 待确认 / 已拒绝 概览 |
| `POST /api/ontology/evolve/trigger` | 手动触发一次提候选（重读数据目录 → 待确认区） |

工程化能力：角色化鉴权（`FOOD_ADMIN_KEY`/`FOOD_READ_KEY`，默认 fail-closed：未配置或 key 不匹配一律 401；key 可走环境变量或 `config/api_keys.json`）、多租户与行级隔离（`config/tenants.json` 租户注册表 + 数据访问层强制租户条件，缺上下文 fail-closed）、严格鉴权灰度开关（`FOOD_STRICT_AUTH`，默认关）、上传体积上限（`FOOD_MAX_UPLOAD_MB`，默认 50MB，超限 413 且不落盘）、令牌吊销 / 刷新轮替 / 限速防爆破（`POST /api/auth/revoke|refresh|ban|unban`）、SSO/OIDC(JWT) 可选适配器（`codes/sso.py`，本地凭据优先）、增量重建（数据 hash 检测，变了才重建）、Docker 一条命令部署（`docker compose up -d`）、结构化日志 + 哈希链审计账本。证据链诊断开关 `FACTORY_EVIDENCE_CHAIN`（默认关，打开后只在 `advisory.evidence_chain` 附加 accepted/escalated 判定，不改答案）。

全库 `/api` 路由 **71 条**（`scripts/check_route_reachability.py` 的统计口径：前端可达 16、测试/文档可达 63、allowlist 6；前两项是同一批路由上的**重叠子集**（一条路由可同时被前端与测试引用），第三项是 allowlist 文件条目数，三者口径不同，**不能相加**，无新增断链）。路由族按域拆在 `codes/routes/`，`api_server.py` 只做装配。

## MCP：让 Agent 直接连上工厂知识库

除 REST API 外，同一套知识库也通过 **MCP（Model Context Protocol）** 暴露给 AI Agent。`codes/mcp_server.py` 是纯标准库实现，stdio JSON-RPC 2.0，无需 MCP SDK；Claude Desktop、Cursor 或自研 Agent 配好后可直接问数据、追溯源、看统计。

暴露四个工具（与 `tools/list` 逐字对应）：`ask`（自然语言问答，答案带可回溯 evidence）、`trace_forward`（批次 → 产品 + 原料）、`trace_reverse`（原料 → 受影响批次 → 产品）、`stats`（知识库统计）。

一行启动（stdio 模式，由 MCP 客户端拉起，不自己监听端口）：

```bash
cd codes && python mcp_server.py        # 默认 food 库；FOOD_KB=<kb> 切换
```

客户端配置片段（`mcpServers`，`args[0]` 换成你的检出目录下 `codes/mcp_server.py` 的绝对路径）：

```json
{
  "mcpServers": {
    "factory-ontology": {
      "command": "python",
      "args": ["<你的检出目录>/codes/mcp_server.py"],
      "env": { "FOOD_KB": "food" }
    }
  }
}
```

> **边界（写清，别留隐坑）**：当前 `ask` 对已注册知识库可用；`trace_forward` / `trace_reverse` 的 IRI 前缀与关系仍是 **food 库专用**（`Food_*` 硬编码），对非 food 库返回空结果。`serverInfo.version` 读 `codes/run.py` 的 `__version__`，与 API、前端同源。工具名与 `inputSchema` 由 `scripts/check_mcp_contract.py` 在 CI 里钉死，改坏会红。

### MCP 安全边界

MCP 让 Agent 直接连上知识库，也带来一类新风险：**工具投毒**（tool poisoning）——恶意指令藏在工具描述或参数 schema 里，诱导 Agent 做用户没让它做的事。CSA 2026 年白皮书把这类攻击和 rug pull 列为 MCP 集成层已确认威胁。本仓的处理方式：

- **暴露面只读**：`ask` / `trace_forward` / `trace_reverse` / `stats` 四个工具全部只读，MCP 层没有任何写接口。建模、本体演进、文档入库这些写操作只在 REST API 侧，且有 admin Key，不经过 MCP。
- **stdio 由你的客户端拉起**：服务不监听端口、不自己常驻。只接你信任的 MCP 客户端配置，不要把 `mcpServers` 配置片段从不可信来源复制粘贴。
- **描述静态校验**：`scripts/check_mcp_safety.py` 在 CI 里钉死工具描述形状——单行短文本、无 URL 与邮箱、无「忽略之前」类指令措辞、无 markup 片段、参数名不含 `cmd`/`path`/`file`/`url` 等危险字段。改坏描述会红，防止注入静默混入。

> 安全门只覆盖描述与 schema 的形状。客户端侧的工具审批、调用日志、权限隔离属于接入方责任，本仓不替你做。

## 实测数据

以下数字均为仓库内 benchmark 实测（标准答案从源数据用确定性逻辑计算，不手写）。**已用 19 个行业合成数据集 + UCI 公开数据集做全行业验证**，共 **21 个已注册知识库**（阀门、化工、机械制造、船舶、环保工程、食品溯源、图书库存、能源站、汽车零部件、电子元件、家电、纺织服装、塑料制品、医疗器械、家具、五金加工、波纹管、地震勘探、通用制造，另含 AI4I 预测性维护公开数据集与 1 个示例电力库）。换行业只换词典、schema 与公理集，规则引擎与检索链路代码不动。

| 领域 | 数据集 | 规模 | 评测问题 | 本体命中率 |
|------|--------|------|----------|-----------|
| 制造业（预测性维护） | UCI AI4I（公开） | 10,000 行 | 61 | **61/61 = 100%** |
| 图书库存 | library_inventory（合成） | 10 行 | 13 | **13/13 = 100%** |
| 能源电站设备 | energy_station（合成） | 10 行 | 13 | **13/13 = 100%** |
| 食品企业 | food_products（合成） | 8 产品 | 9 | **9/9 = 100%** |
| 阀门厂 | valve_products（合成） | 8 产品 | 9 | **9/9 = 100%** |

对照：裸 LLM（不加本体、直接把数据喂给模型）同批问题命中 7/9 = 78%，差的恰好是计算类（平均值、总和），详见[方法论文-本体vs裸LLM](docs/方法论文-本体vs裸LLM.md)。

外部问法集（人按真实台账改写，99 题）的逐库数字与 8 个误答题公开挑战见[外部题集实测榜单](docs/落地页-外部题集榜单.md)。两套口径分开算，不混成一个百分比。

> 这张表用的是 `benchmark.py` 的题集（ai4i 61 题等），与下一节 `scripts/eval_qa.py` 的 331 题是**两套不同的评测集**，题目数与判分口径都不同，不要混用。

其他验证：GraphRAG 开放式问题 8/8；同义词容错 8/8；**pytest 267 项全过 + 2 项 skip（CI 与本地自检门都跑这条）**。公理推理：valve 17 条公理推出 194 条、food 23 条公理推出 22 条，两轮内到不动点，纯标准库。（图持久化 `graph_store.py` 已恢复，5 万实体实测见[规模化](docs/规模化.md)，加载仍慢于内存图。）

复现：

```bash
cd codes
python csv_to_owl.py data_ai4i/ai4i.csv output/ai4i.nt
python benchmark.py data_ai4i/ai4i.csv
python csv_to_owl.py data_library/library_inventory.csv output/library_inventory.nt
python benchmark.py data_library/library_inventory.csv
python csv_to_owl.py data_energy_station/energy_station.csv output/energy_station.nt
python benchmark.py data_energy_station/energy_station.csv
python csv_to_owl.py data_food/food_products.csv output/food_products.nt
python benchmark.py data_food/food_products.csv
python valve_demo.py
```


## 评测基线与自检门

**问答评测集**（`scripts/eval_qa.py`，确定性生成，标准答案全部由真实 CSV 算出，零人工标注、不调模型）：8 个行业 KB、共 **331 问**（可答 250 + 无答案 81），五类问法（普通属性 / 类型词作主语 / 多实体多表 / 否定或比较 / 无答案）。判分把 **未命中（诚实拒答）≠ 误答（有答案但答错）≠ 编造** 分列。

历史地板（v0.5.0，对照用）：命中 **63.2%（158/250）**、误答率 **14.4%**、编造 0（无答案 81 题正确拒答 40）。当时最大短板是误答，现已降到 0。

> `scripts/eval_qa_baseline.json` 现在存的是 **v0.6.0（2026-11-10 复核）** 的实测：250/250、误答 0、编造 0、空答 0、无答案 81 题全部正确拒答。它由 `run_all_gates.py` 的回归门自动落盘，**不要手改**——它就是这个门要比对的参照物。逐 KB 分维度明细在 `per_kb.<kb>.by_category`。

> 口径说明：该基线是 `ontology_qa_v3.answer` 的 in-process 口径（规则 + 本体这一确定性地基），**不含** LLM 润色 / 文档 RAG 融合 / GraphRAG 与混合检索兜底层。

**外部问法集（另一套，不混算）**（`scripts/eval_qa_external.py` + `scripts/qa_external_questions.jsonl`）：99 题由人按真实台账改写，standard answer 由 csv 模块从原始 CSV 确定性算出，不取自问答引擎。2026-12-19 实测：**可答 95 题命中 55（57.9%）**，未命中 32（诚实拒答），**误答 8（8.4%）**、编造 0，无答案 4 题正确拒答 4/4；按库分 valve 32/50、food 23/45。结构化结果在 `scripts/external_results.json`（命中/未命中/误答/编造四项分列）。

> 两套口径不同，**不能合成一个百分比**：331 题是同一批台账自动生成的"自证"，99 题外部集是"别人换个说法问"的补充，才是公开可加题的基准。自证集 250/250 全通，外部集只有 57.9%、误答 8，这个落差是真实的——用自己生成的题考自己会系统性高估，外部集才是校准尺。57.9% 不粉饰成"全通"。

**误答 8 题（公开挑战，欢迎 PR 修）**：都是外部问法揭出的真实缺口，不是判分错误。valve 侧 4 题——「质检记录一共存了多少条」期望 24 得 105（count 路由到别的实体）、「法兰连接的产品有几款」期望 7 得 8（连接条件漏过滤）、「A / B 级信用客户有几家」期望 4/3 得 0（信用等级字段未被识别）；food 侧 4 题——「原料入库一共多少条记录」期望 10 得 68、「已经停掉的批次有几个」期望 1 得 9（status 别名漏映射）、「质检都查了哪些项目」期望项目名集合却返回 IRI 列表（set 取值层级错）、「RM010 猪肉馅库存多少」期望 250 得「1 个」（cell 被当成计数）。这 8 题的 golden 全部由 CSV 算出，修引擎即可翻正，标准答案不动。

**加题方式**：PR 往 `scripts/qa_external_questions.jsonl` 加一行 JSON，`golden_rule` 写清 op/表/列/条件；CI 的 `external-qa` job 自动跑并校验四项数字分列。**不许改 golden 算法来让题过**，标准答案只能由 CSV 算出。

**二十九道自检门**（一把跑全部门，纯标准库，各门自起临时端口并收尾）：

```bash
python scripts/run_all_gates.py          # 全部 29 门（含 4 个最慢的评测/度量门）
python scripts/run_all_gates.py --fast   # 跳过慢门，25 门
```

门目：KB 注册表与词典分层 · 商用加固（鉴权/方言/审计链）· 编排上半截 · 问答信封与未命中 · 实例名直查回归 · 模型建议层 · 证据链判定层 · 证据扩展环（O-SAG2）· 记忆端结构化取据接口 · 三段候选进 fusion（空转门）· 检索侧重排（A/B 零回归）· 原文证据可回溯（full_text/quote）· 证据量尺（对外白名单语料 G1~G5）· 本体语义桥 · 本体桥类型约束 · 本体自演进（人在环：候选不污染词典 / 人拍板并入 / 幂等 / 回退对称 / 现场逐字节还原）· 演进确认只认待确认区 · 本体 IRI 完整性 · 本体建模坑 lint · SHACL 实例校验 · 词典碎片与跨库对齐 · 本体检查（5 类核查·打分制）· 本体逻辑一致性 · 边界自检（甲方痕迹/依赖）· 仓库单测（pytest）· 问答评测基线（回归门）· CQ 基线 · 留出域泛化 · OQuaRE 结构度量。

> 2026-12-10 实测：pytest **267 项全过 + 2 项 skip**、全门 **29 门全绿**、边界自检 0 违规。
> 提醒一句：在带「批量删除确认」的系统级守卫下跑，pytest 跑完后的临时目录清理会被拦，该门会返回非 0——测试本身是全过的（用 `--junitxml` 可以核实 0 失败）。


## 一键启动

```bash
./start.sh     # Linux / macOS / Git-Bash：装依赖 → 构建 Web → 启动 api_server
start.bat      # Windows
```


## 文档

- [方法论文-本体vs裸LLM](docs/方法论文-本体vs裸LLM.md)：实证论文，本体规则引擎 100% vs 裸 LLM 78%（+22pp）
- [本体公理集与小型推理机](docs/本体公理集与小型推理机-20261110.md)：跨行业种子怎么生成、公理有哪几种、问答怎么接，以及推理机第一次跑就撞出来的三个导出器问题
- [泛化方法论](docs/泛化方法论.md)：schema 驱动建模 + 本体驱动混合检索 + 本体约束，多领域 benchmark 实证
- [方法论-两阶段泛化建模](docs/方法论-两阶段泛化建模.md)：9 大行业横向验证提炼的通用建模方法论
- [部署](docs/部署.md)：小型企业部署指南（API + APP + 语音）
- [新机器部署验收](docs/新机器部署验收.md)：全新机器逐项走通「部署→配置→启动→建模→问答→评测→知识库→资产」的验收清单
- [本体与词典的关系](docs/本体与词典的关系.md)：本体管结构与关系，词典管叫法，两者边界
- [开源调研](docs/开源调研.md)：本体/知识图谱开源生态调研
- [规模化](docs/规模化.md)：从内存图到图数据库的升级路径
- [逻辑推理与可解释](docs/逻辑推理与可解释-设计.md)：轻量 + 确定性 + 可解释设计
- 贡献规范见 [CONTRIBUTING.md](CONTRIBUTING.md)
- 安全问题的报告渠道见 [SECURITY.md](SECURITY.md)（不要开公开 Issue）


## 贡献指南

欢迎提 issue 和 PR。

- **Bug 报告**：附复现命令（数据文件 + 问题 + 期望/实际输出）
- **安全问题**：不要开公开 Issue，按 [SECURITY.md](SECURITY.md) 的渠道私下报告（GitHub Security Advisory，或经官网联系方式转发）
- **PR 要求**：代码 + 对应测试；`cd codes && python -m pytest tests`（或在仓库根跑 `python -m pytest codes/tests`）；涉及问答能力的改动，附 benchmark 复现结果
- **入库数据一律用合成数据**：仓库不接收任何真实工厂数据
- **保持词典驱动**：不要在规则引擎里硬编码具体中文词，字段语义走 lexicon
- 提问模板类改动，先看 `ontology_qa_v3.py` 的模板顺序注释，避免同类劫持回归


## 版本

当前版本 **v0.6.3**。版本历史见 [CHANGELOG.md](CHANGELOG.md)。

0.6.x 为当前版本线（0.6.3 前端版式对齐企业基座并收紧服务监听；0.6.2 修实例名直查与人在环确认边界：问「某实体某属性」不再把实体名当取值数行数，确认候选必须来自待确认区；0.6.1 起含证据层：答案附原文行区间与四态判定；公理集与小型推理机：跨行业种子按数据里真实的边生成公理集、零依赖前向链推理机、前端「公理与推理」页可改可跑可试问、问答链路接入 `mode=axiom` 并带依据）；0.5.x 为本体自定义 + 本体自演进（人在环的候选提报 / 并入 / 回退，含端到端自检门）；0.4.x 为多租户与行级隔离 + 鉴权加固 + 令牌吊销/刷新与限速 + SSO 适配 + 自助建模目录浏览/自动匹配 + 建模质量与合规治理；0.3.x 为问答解析层修复 + 词典资产闭环 + 版本号统一为单一事实源；0.2.x 为 schema 驱动重构 + 检索/评测/上传/前端增强；0.1.x 为 schema 驱动重构基线；2.9.x 及更早为重构前的能力演进。


## 开源与闭源：开源算法原子层 + 闭源编排层

**本仓库是开源算法原子层，甲方可自行下载、独立部署运行。** 工厂本体建模、公理集与小型推理机、规则问答（本体认知原子）、GraphRAG 与混合检索（rag 原子）、数据事件（事件原子）等原子能力，全部开源可自部署，换任何行业数据即用，且可被闭源侧编排器通过 REST 原子接口按需组合调度。

**配套的闭源是开发方（我们）服务甲方用的编排层**——负责建模编排、人在环确认、反馈学习、交付打包，**服务完甲方即走，闭源代码不留存甲方**。闭源不承载算法实现，算法全在开源侧。甲方拿到的是：可独立运行的开源算法原子 + 交付产物（定制语义资产 + 报告），不依赖闭源服务也能长期自维护。

在真实的工厂落地中，企业数据与知识的循环由配套的闭源服务完成：

- **数据不出厂**：建模、问答、评测、交付全部在工厂本地完成，甲方数据永不上传，语义资产沉淀在企业自己的环境里
- **建模**：FDE（领域工程师）用配套工具导入企业真实数据（MES/ERP/台账或数据库直连），自动建模 + 人工校准词典，产出企业专属本体
- **循环提升**：问答 → 人在环确认 → 反馈学习 → 资产版本化，本体与词典随使用持续精进，形成"越用越懂这家工厂"的循环

闭源侧以 **harness 三循环**驱动这套自进化：加工循环负责建模与交付，服务循环接收现场问答与反馈，学习循环把反馈沉淀成假设、经人在环确认后合入本体或回滚，每次合入都生成资产版本。开源仓库给出确定性的算法原子（认知/rag/事件），闭源 harness 完成数据的循环治理与交付编排。

> 诚实边界：本仓库开源侧交付的是**可复用的算法原子与确定性内核**，含**本体自演进的人在环闭环**（候选自动提 → 人拍板并入 → 版本化 → 可回退）；跨系统的自动化编排、基于运行数据的反馈学习闭环由闭源侧实现，开源侧不包含也**未证实**。

开源给出算法原子与确定性内核，闭源交付完整的服务能力。


## 诚实边界

- **能力边界**：规则引擎覆盖结构化查询（数量/极值/平均/过滤/范围/计数）；开放式/关系/模糊问题走 GraphRAG 或 LLM 兜底，命中率不保证
- **本体定位**：轻量 JSON schema + 一层人可读的公理集，**不是 W3C OWL/RDFS 完整推理体系**。推理机只做前向链（RDFS 继承 / domain-range / 属性链 / 单值 / 不相交 / 业务规则），没有反向链、没有 sameAs、不做基数求解；撞到矛盾只报告不修；产物写 `output/reason/` 与 `closure.nt`，**不写回** `output/<kb>.nt`
- **公理集覆盖面**：种子靠表名里的词认角色，认不出的行业生成的是空公理集 + 一条跳过原因，不硬编。21 个注册库里 5 个已有分库公理集文件（valve / food / chem / bellows / seismic），但只有 valve / food 实际跑出并验证过推理效果（+194 / +22 条），其余 16 个还没有分库公理集文件
- **命名空间处理**：数据里「类」和「对象属性」不在同一个 `#` 前缀时（食品库就是这样），按局部名做**唯一**匹配回退到数据里真实的 IRI，回退明细写进报告的 `prefix_fallbacks`；有歧义就不推
- **数据形态**：最适配结构化台账（单表/多表 CSV）。非结构化文档（PDF/DOCX/TXT/MD）经 `/api/admin/doc/ingest` 入库后可被问答的 doc 分支检索，答案附原文切块出处，不生成编造内容；这部分走向量语义检索，依赖本机 Ollama embedding 与 chromadb，缺依赖时如实降级。本体公理的种子定位仍是子串匹配 + 同义词扩展，不走语义检索
- **规模**：内存图为主，台账级（≤10 万实体）；SQLite 图持久化（`graph_store.py`）已恢复但加载仍慢于直接解析，小库继续走内存图；20 万实体本机未跑完，**没有**百万级实体方案，详见 `docs/规模化.md`
- **词典校对**：自动词典偶有误判，关键字段需人工确认；本体自演进的候选质量取决于提取器——LLM 不可用时降级为 n-gram 滑窗，会切出「已入库」「华北」这类碎片，必须人工筛；本仓库内该能力目前只经自检门验证，尚未沉淀真实并入成果（现有别名仍来自正常建库与人工维护）
- **LLM 稳定性**：本地小模型偶发空响应，生产建议用更强模型
- **鉴权**：严格鉴权开关（`FOOD_STRICT_AUTH`）**默认关闭**——默认部署下本体结构与图端点仍可匿名读；多进程/多实例部署下，令牌吊销名单与限速计数为本地状态文件，**多实例不共享**；MySQL/PostgreSQL 行级隔离**只有代码、未在真库验证**；LDAP 适配器仅为接口占位（未实现）；SSO 只落地 JWT 直验（HS256 / RS256），未做完整 OAuth2 授权码流程。多实例部署请先跑 `python codes/token_guard.py check`（或调 `deployment_check()`）自检状态目录是否共享。
- **建模合规上限**：实体扩展描述项齐备率可达 **77%**（等价类无真实同义词可依据，不伪造；等价类不可提升是诚实结论），具名子类未做实例级归类
- **工程化程度**：有 CI / pytest / Docker 基础部署，无分布式，无大规模生产部署故事。它是可复现的方法论实现，不是开箱即用的生产平台
- **原子化边界**：开源侧交付算法原子（认知/rag/事件）与确定性内核，**并含本体自演进（人在环：候选自动提、并入靠人拍板、可回退）**；跨系统的自动化编排、基于运行数据的反馈学习闭环在闭源侧，本仓库不包含也未证实


## License

[Apache License 2.0](LICENSE)

**开源算法原子层，免费可自部署**：本仓库的全部算法实现（本体认知原子 / rag 原子 / 事件原子等）以 Apache-2.0 开源，免费供甲方下载、独立部署、被闭源侧编排调用。闭源编排层为开发方服务甲方的独立交付物，不在本仓库开源范围内，亦不随本仓库分发。

部分机制借鉴自开源项目（详见 [NOTICE](NOTICE)）：schema 驱动建模借鉴 [sme-decision-ontology](https://github.com/zhengjinjun1975/sme-decision-ontology)，逻辑推理桥借鉴 [OpenSPG/KAG](https://github.com/OpenSPG/KAG)，均为 Apache-2.0。

---


## ⭐ 支持这个项目

如果你觉得 factory-ontology 有用，请花 3 秒给我们一个 **Star**：


**Star 的意义**：
- 让更多需要"工厂数据问答"的人找到这个项目
- 激励我们持续迭代（新行业词典、问答能力、GraphRAG 增强）
- 开源维护者最需要的正向反馈

**反馈与贡献**：有问题提 [Issue](https://github.com/data3oil/factory-ontology/issues)，有想法提交 PR，欢迎一起把工厂数据问答做得更好。


## 谁在用

这套原子在制造业一线的真实约束下跑着——数据脏、没人标、验收没标准：

- **油田物探**：地震资料处理现场的台账与成果数据问答
- **精细化工**：设备、工艺、批次数据问答
- **阀门制造**：产品参数、试压记录、材料牌号问答
- **石油石化**：现场设备台账问答

以上案例经客户同意后只披露到行业，不披露客户名称与可识别信息。核心算法层以 Apache-2.0 开源，可自由下载、部署、商用；行业落地实施与商业授权由三油科技提供（见[官网开源项目页](https://www.data3oil.com/open-source/)）。


## 谁在维护

本仓库由**三油科技**（data3oil.com）维护：

- **维护方**：三油科技 —— 制造业一线的 AI 落地实施
- **官网**：https://www.data3oil.com ｜ **开源项目页**：https://www.data3oil.com/open-source/
- **技术观察与落地手记**：公众号「AI驱动数字化转型」
- **授权与合作**：商业授权、行业落地实施、技术咨询，可通过官网或仓库 Issue 联系

**仓库归属与授权**：本仓库版权归三油科技所有，以 Apache-2.0 授权开源（见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)）。任何组织或个人可自由下载、部署、修改、商用，无需申请许可。商标、服务标识与官网内容不随本授权授予。

**关于数据**：仓库不接收任何真实工厂数据入库，入库示例一律为合成数据。若你在使用中发现数据外传风险，请直接提 Issue，这属于最高优先级问题。
