# factory-ontology

**工厂本体驱动的数据问答框架。** 把结构化台账变成可自然语言提问的语义知识图谱，CSV 进，答案出，每个答案都带证据。

[![Version](https://img.shields.io/badge/version-0.6.3-blue.svg)](CHANGELOG.md)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![CI](https://github.com/data3oil/factory-ontology/actions/workflows/ci.yml/badge.svg)](https://github.com/data3oil/factory-ontology/actions)

## 看看它跑起来的样子（真实输出）

用随仓库的阀门台账 `data_valve/`（8 张表：产品 / 批次 / 投料 / 原料 / 质检 / 设备 / 客户 / 销售），一条命令建模，然后自然语言问数据：

```bash
cd codes

# 1. 八张台账建一张本体（CSV → 实体-关系图）
$ python run.py setup-schema data_valve config/ontology_schema.json valve
[1/3] 加载多表数据 data_valve
      -> 8 表: ['valve_batch_ingredient', 'valve_batches', 'valve_customers', 'valve_equipment',
                'valve_products', 'valve_qc', 'valve_raw_materials', 'valve_sales']
[2/3] 加载 schema + 约束校验
[3/3] 建统一本体 -> valve.nt
✅ 本体: 1065 行 N-Triples | 图 142 节点/173 边
   类型体系: ['Enterprise', 'BusinessObject', 'Product', 'Customer', 'Sale',
              'Equipment', 'RawMaterial', 'Batch', 'BatchIngredient', 'Qc']
   语义域: ['生产域', '采购域', '销售域']
   词典: lexicon_valve.json（72 个属性名）

# 2. 自然语言问数据（不用 SQL）
$ python run.py ask "一共有多少种阀门产品"
共有 6 种类型

$ python run.py ask "价格最高的阀门是什么"
最大价格的记录: 对夹蝶阀 D371X-10 (价格=2560.0)

# 3. 顺着本体里的边问 —— 外键不是字符串，是关系
$ python run.py ask "质检单 Q001 检测的是哪个批次"
Q001 的质检批次是 B007

$ python run.py ask "批次 B001 用了哪些原料"
B001 的原材料（2 条）：密封圈、螺栓

# 4. 公理集推理：沿数据里真实存在的边推跨表关系（17 条公理，纯标准库）
$ python axiom_reason.py --nt output/valve.nt --schema config/ontology_schema_valve.json \
      --axioms config/axioms/valve.json --out-dir output/reason/valve
推理完成：原始 1065 条 → 新增 194 条（2 轮，毫秒级）
  公理 17 条（派生 6 / 链 2 / 单值 2 / 不相交 4 / 业务规则 3）
  ⚠ 引用断裂 30 条（已在内存修正，原文件未动）
```

台账变成能对话的图谱，每个答案都能对上原始记录。这就是"CSV 进，答案出，带证据"。推理机推出来的每条新事实都带「由哪条公理、从哪几条推的」，不是黑箱。

> 上面四段输出都是在本仓库的干净检出上实跑的结果，可以逐字复现；问答的顺序可能因哈希遍历不同略有差异，条数与内容不会变。

## 目录

- [看看它跑起来的样子（真实输出）](#看看它跑起来的样子真实输出)
- [工厂本体是什么](#工厂本体是什么)
- [它解决什么问题](#它解决什么问题)
- [面对中小企业：为什么这么设计](#面对中小企业为什么这么设计)
- [思路：本体是受限的 schema](#思路本体是受限的-schema)
- [与主流路线的区别](#与主流路线的区别)
- [检索：确定性优先的降级链](#检索确定性优先的降级链)
- [公理集与小型推理机：把「跨表关系」写成人能读的规则](#公理集与小型推理机把跨表关系写成人能读的规则)
- [本体自定义与自演进：把本体的运维交回企业自己](#本体自定义与自演进把本体的运维交回企业自己)
- [落地路线：七步从零到被使用](#落地路线七步从零到被使用)
- [快速开始](#快速开始)
- [公共工业本体词典](#公共工业本体词典)
- [核心概念](#核心概念)
- [架构](#架构)
- [数据](#数据)
- [REST API](#rest-api)
- [Web 前端](#web-前端)
- [实测数据](#实测数据)
- [评测基线与自检门](#评测基线与自检门)
- [模型配置](#模型配置)
- [设计原则](#设计原则)
- [文档](#文档)
- [一键启动](#一键启动)
- [贡献指南](#贡献指南)
- [版本](#版本)
- [开源与闭源：开源算法原子层 + 闭源编排层](#开源与闭源开源算法原子层--闭源编排层)
- [诚实边界](#诚实边界)
- [License](#license)
- [⭐ 支持这个项目](#-支持这个项目)
- [谁在用](#谁在用)
- [谁在维护](#谁在维护)

**它能帮你解决**：
- 🏭 **数据看不懂** → 业务人员用自然语言问"报警的空压机有几台"，不用 SQL
- 🔍 **信息难找** → 台账/MES/ERP 数据秒变可问答知识图谱
- 📊 **答案可溯源** → 每个回答带证据，不靠模型瞎编
- 🔒 **数据不出厂** → 本地建模本地问答，甲方数据不上云

**30 秒上手**：`cd codes && python run.py setup-schema data_valve config/ontology_schema.json valve && python run.py ask "有多少台设备"`

**在真实工厂里跑起来**：三油科技（data3oil.com）用这套原子在石油石化、精细化工、阀门制造等现场做落地实施——从 CSV 台账建模，到现场人员用自然语言问数据，到答案带证据回到决策桌上。想看这套东西在真实约束下怎么用（数据脏、没人标、验收没标准），以及人机分工怎么设计，读 [官网案例](https://www.data3oil.com) 或公众号「AI驱动数字化转型」。

大模型很聪明，但它不认识你的数据表。把台账直接丢给 LLM，它编起数字来理直气壮。这个仓库的做法很朴素：先让数据自己说话，再让模型在数据划定的圈子里回答。本体就是这个圈子。

> **原子化定位**：本仓库是**本体认知原子**底座（schema 驱动建模 + 公理集与小型推理机 + 规则问答 + 本体约束），并组合提供 **rag 原子**（本体引导 GraphRAG + 向量混合检索）与 **事件原子**（数据变更事件），共同构成一套可复用、可组合、可被闭源侧编排的**开源算法原子层**。换工厂只换「域」（数据/词典/schema），原子代码不动。

## 工厂本体是什么

工厂本体，是把一家工厂的数据结构（MES/ERP/台账）翻译成机器能读懂的领域知识图谱：一张表是什么实体（设备/产品/原料/批次）、字段是它的什么属性（编号/数值/状态/类型）、表之间怎么关联（生产/消耗/交付）。建好本体，业务人员就能用自然语言问数据，系统在本体划定的范围内确定性回答，并给出依据。

核心路径一句话：**CSV/结构化数据 → 工厂本体建模（schema 驱动）→ 自然语言问答 + 溯源 + GraphRAG 检索**。

**一企业、一行业、一数据**：每个企业绑定一份独立本体，用其所在行业的数据建模，数据与知识在工厂本地完成流转。换一个工厂，换一份 schema 和词典，代码不动。

## 它解决什么问题

工厂现场三个真实场景：

| 场景 | 现状 | 代价 |
|------|------|------|
| 数据看不懂 | MES/SCADA/台账数据躺在系统里，业务和运维人员不会 SQL | 决策靠老师傅拍脑袋 |
| 信息难找 | 查“哪台设备要维护”要翻系统、等 IT 排期 | 响应慢，活等人 |
| 知识断层 | 老师傅退休带走经验，新人对着字段名猜含义 | 经验流失 |

这个框架把结构化数据变成可自然语言提问的问答系统。业务人员问“报警的空压机有几台”，系统回答，并给出依据。回答不靠模型猜，靠本体里的确定性计算。

## 面对中小企业：为什么这么设计

这套方案锚定一个具体人群：**没有专职数据团队的中小工厂**。他们的现实约束决定了技术选型。

- **没有 IT 排期**：不能等两周让 IT 搭数据仓库，要当天能用。所以零依赖、一条命令启动、不引第三方框架。
- **数据在本地**：生产台账、设备数据不能上云，要留在本地。所以核心路径纯标准库，可完全离线，Ollama 本地模型即可。
- **要能复现**：决策要能追责，“为什么是这个数”要答得上来。所以规则引擎确定性优先，答案带证据，不靠 LLM 猜。
- **换行业要快**：今天做阀门，明天做化工，不能重写系统。所以词典、schema、字段映射全外置，换领域只换配置。

这不是通用 AI 平台，是一个能落到单台笔记本、带进厂区的确定性问答内核。

## 思路：本体是受限的 schema

核心路径一句话：**CSV/结构化数据 → 本体建模（schema 驱动）→ 自然语言问答 + 溯源 + GraphRAG 检索**。

本体在这里不是 W3C 的完整 OWL 推理体系，而是一份轻量 JSON schema。它声明三类东西：实体（有哪些表、哪些类）、关系（表与表怎么关联）、属性角色（哪个字段是编号、哪个是数值、哪个是分类）。schema 驱动建模把多张表统一成一张“实体-关系-属性”图，输出标准 N-Triples，下游的规则引擎和 GraphRAG 消费同一份产物。

在 schema 之上，还有一层**人可读、可改的公理集**（`config/axioms/<kb>.json`）和**一个只做前向链的小推理机**（`axiom_reason.py`，零依赖）。它补的是 schema 管不到的那部分：跨表关系（产品经批次走到原料）、单值约束（型号编码不能有两个值）、类不相交（产品不能同时是客户）、以及「质检不合格 → 批次待处理」这类业务规则。**这不是 OWL 推理机**：没有反向链、没有 sameAs、不做基数求解，撞到矛盾只报告不修。宁可少推，也不推错。

轻，所以快。换一个工厂，换一份 schema、一份词典、一份公理集，代码不动。

**诚实定位**：适用场景是中小工厂、台账级结构化数据（单表或多表 CSV）。不是通用 AI 平台，不是大规模图数据库方案，不处理非结构化文本。本体是受限 schema，回答能力限定在结构化查询模板之内。能力边界见[诚实边界](#诚实边界)。

## 与主流路线的区别

| 路线 | 做法 | 短板 |
|------|------|------|
| Text-to-SQL | 让 LLM 直接生成 SQL | 公开基准上 Spider 87%、BIRD 63%，再往上靠针对具体库适配。表结构一变就要重来，还要防它生成写库语句 |
| 向量 RAG | 语义相似度检索 + LLM 生成 | 答案流畅，但来源不可控，幻觉难根除。追问“为什么是这个数”，答不上来 |
| 本体规则引擎 | 本体约束 + 确定性计算 + 证据溯源 | 查询被限定在结构化模板内，开放式问题仍需 LLM 兜底 |

本方案取第三条路。本体把表变成受限 schema，规则引擎在 schema 内确定性回答：数量、极值、平均、过滤、范围、计数。答案精确、可复现、零 token。规则覆盖不到的开放式问题，降级到本体引导的 GraphRAG 和 LLM。代价明确：不写 SQL 换来的确定性，边界就是模板本身。

## 检索：确定性优先的降级链

这套系统不是单一检索，是一条**确定性优先的降级链**：

```
规则引擎（确定性，零 token）
  → 公理推理机（确定性，读公理集推出来的事实作答，带依据）
  → 逻辑推理桥（LLM 转逻辑查询后确定性执行）
  → 本体引导 GraphRAG（沿关系路径扩种子，子图检索 + LLM）
  → 向量混合检索（BM25 稀疏 + 本地向量语义，RRF 融合）
  → LLM 兜底（咨询/建议类问题，诚实声明不编数据）
```

- **规则引擎**（`ontology_qa_v3.py`）兜住结构化查询：数量/极值/平均/过滤/范围/计数，确定性、可复现、零 token。
- **公理推理机**（`axiom_service.py` + `axiom_reason.py`）在两种时机介入：规则答上了但**没有行级证据**（只有话术）、或规则直接没答上。它只认公理集里写明的问法（每条公理带 `ask.terms`），命中了且找到实体才开口，答的是推理产物（如「P004 用了哪些原料」→ 沿 `批次→投料→原料` 推出来的 4 项），并附「哪条公理、由哪几条推」。不命中返回 None，链路原样往下走，行为不变。所以「有多少台设备」仍然归规则引擎，公理不抢。
- **逻辑推理桥**（`logical_qa.py`）把“有多少种球阀”这类需多步推理的问题，LLM 转成逻辑查询后交给确定性执行器。
- **本体引导 GraphRAG**（`graph_rag.py`）在规则 miss 后，沿本体关系路径扩展种子，子图检索 + LLM 生成，回答带实体关联依据。
- **向量混合检索**（`bm25_retrieval.py` + `vector_retrieval.py`）用 RRF 融合 BM25 稀疏命中和本地向量语义命中，覆盖“最贵的产品”“油轮有几艘”这类语义模糊查询。embedding 失败时回落到 BM25，不阻塞。
- **LLM 兜底**区分两类：数据缺失的极值查询（如实说“知识库无该数据”不编数字）、咨询建议类问题（给专业建议，声明无唯一答案）。

**本体与 RAG 的融合**不是"先检索后问答"两张皮，而是本体约束整个检索过程：本体限定可查的实体与属性（回答不越过 schema 圈定的范围），规则引擎给确定性结果，GraphRAG 沿本体关系路径扩展证据，混合检索做语义召回，最后证据溯源把答案钉回源数据。三层各自兜底，共同形成一条从确定到模糊、从规则到生成的完整链。

## 公理集与小型推理机：把「跨表关系」写成人能读的规则

前面那条链里，「产品用了哪些原料」这种问题，规则引擎答不了，因为它不是在一张表里做过滤——它得知道**产品经批次走到原料**这条路。这条知识 schema 表达不了，硬编码进代码又违背「换行业只换配置」。所以加了一层：**公理集 + 一个小推理机**。

### 为什么不是给某个行业写死一套

这个项目是跨行业的。公理集要是绑死 `Valve_products`，换个库就是废的。所以分两层：

- **种子**（`config/axioms/_seed.json`）：只认「角色」——哪张表是产品、批次、原料、质检、设备。判据是表名里的词（product / batch / material / ingredient / qc…），不写死任何一行的表名。
- **分库公理集**（`config/axioms/<kb>.json`）：种子按该库的实际数据生成一遍，之后就以这份文件为准，人可以改。

生成时最有用的不是角色识别，是**沿数据里真实存在的边找路径**。种子不去猜「应该有什么边」，而是看这个库里实际有什么、几步能走到。走不通就不生成，并在面板上写明跳过了什么。

### 四层结构

```
config/axioms/_seed.json      角色定义 + 链模板 + 质检规则模板
        ↓ generate(kb)
config/axioms/<kb>.json        该库公理集（人可改，前端改的就是它）
        ↓ axiom_reason 前向链跑到不动点
output/reason/<kb>/closure.nt  原图 + 推导事实（不写回 *.nt）
        ↓ axiom_service.answer
/api/ask 的 axiom 引擎          答案 + 依据（哪条公理、由哪几条推）
```

### 公理有哪几种

| 类型 | 作用 | 例子 |
|---|---|---|
| 类型继承 | 个体类型沿 subClassOf 上溯 | 产品也是 BusinessObject |
| 域值域 | 按 schema 的 from/to 补类型 | 端点对不上就跳过，不硬推 |
| 属性链 | 跨表关系 | `产品→批次→原料 ⇒ hasMaterial` |
| 单值 | 编号类属性多值即冲突 | 型号编码、执行标准 |
| 不相交 | 类之间不能同时成立 | 产品⊥客户、批次⊥质检 |
| 业务规则 | 条件 + 沿一条关系 + 赋值 | 质检不合格 → 批次待处理 → 产品暂停发货 |

实测（两个行业，同一份种子）：

| 库 | 数据规模 | 生成公理 | 推出新事实 | 产品→原料路径 |
|---|---|---|---|---|
| valve（阀门） | 1065 条三元组 | 17 条 | **+194 条**（2 轮） | `producedIn⁻ → usesRawMaterial`（2 步） |
| food（食品） | 453 条三元组 | 23 条 | **+22 条**（2 轮） | `produces⁻ → belongsToBatch⁻ → usesRawMaterial`（3 步） |

路径长度不同，是因为两个库的数据长法不同——种子没有假设「应该几步」。

### 问答怎么接的

`_ask_impl` 里加了一个 `axiom` 引擎，两个入口：规则答上了但**没有行级证据**时先让公理试；规则直接没答上时也先让公理试。命中就进 fusion，`source=axiom` 与 `rule/logical` 同级（确定性），置信 high；不命中返回 None，链路原样往下走。

为什么不是永远优先：**公理只在问法命中 `ask.terms` 且找到实体时才开口**。「有多少台设备」就该归规则引擎，公理不抢。

```bash
# valve 库实测（POST /api/ask）
P004 用了哪些原料   → mode=axiom  气动球阀 Q641F-40P 的用料：密封圈、阀杆、阀体铸件、螺栓（共 4 项）
R001 被哪些产品用到 → mode=axiom  阀体铸件 关联到：弹簧式安全阀 A42Y-16C、升降式止回阀 H41H-16C、球阀 Q41F-16P、气动球阀 Q641F-40P（共 4 项，反向）
哪些产品暂停发货     → mode=axiom  按公理 BR-02，暂停发货的有：弹簧式安全阀 A42Y-16C、对夹蝶阀 D371X-10、升降式止回阀 H41H-16C（共 3 个）
P004 的质检记录      → mode=axiom  气动球阀 Q641F-40P 的质检记录：Q023（共 1 项）
有多少台设备         → mode=rule   有 10 台设备（公理不插手）
```

以上五条均走正式 `/api/ask` 实跑；列举顺序可能因哈希遍历略有不同，条数与内容不变，前四条 `evidence` 分别为 4 / 4 / 3 / 1 条。

### 三条命令跑通闭环

```bash
# 先起服务（另开窗口；见「REST API」节）
cd codes && python api_server.py          # http://localhost:8000，key 取 FOOD_ADMIN_KEY

# 1) 按跨行业种子给这个库生成公理集（也可以在前端点「按种子重新生成」）
curl -X POST localhost:8000/api/axioms/seed -H "X-API-Key: $FOOD_ADMIN_KEY" \
     -H "Content-Type: application/json" -d '{"kb":"valve"}'

# 2) 跑一次推理，看新增多少条、各公理贡献、有没有端点不符
curl -X POST localhost:8000/api/axioms/reason -H "X-API-Key: $FOOD_ADMIN_KEY" \
     -H "Content-Type: application/json" -d '{"kb":"valve"}'

# 3) 试问：看到 mode=axiom 且 evidence 非空，就说明公理接进问答了
curl -X POST localhost:8000/api/ask -H "X-API-Key: $FOOD_ADMIN_KEY" \
     -H "Content-Type: application/json" -d '{"question":"P004 用了哪些原料","kb":"valve"}'
```

想改规则就直接改 `config/axioms/valve.json`（`chains` 加一步、`business_rules` 换条件），再跑第 2 步即可，不用改代码；改坏了保存会被结构校验拦下，不写半成品。

### 前端：公理与推理页

左侧「建本体与演进 → 公理与推理」。这一页是闭环的自检台：顶部统计 + 按种子重新生成 / 跑推理 / 保存；角色识别结果与「种子跳过了什么」；表单编辑（属性链可加步、勾反向，业务规则写「当/则/沿哪条关系」，也可切 JSON 原文直接改）；推理结果（新增条数、各公理贡献、端点不符、规则改写既有状态的清单、带依据的推导样例）；**试问**走正式 `/api/ask`，显示 mode / 引擎 / 置信 / 证据——看到 `mode=axiom` 就说明闭环通了。

保存会先备份旧文件（`.bak_<时间戳>`），结构不合规直接拒绝，不写半成品文件。

> 设计与踩坑记录见 [本体公理集与小型推理机](docs/本体公理集与小型推理机-20261110.md)。那篇里还记着推理机第一次跑就撞出来的三个导出器问题（销售→产品的 30 条边全悬空、`sells` 的 domain/range 写成同一个类、`usesRawMaterial` 的 domain 不是 schema 里那个类）——它们不是推理机造成的，是一直在那儿没人看见。

## 本体自定义与自演进：把本体的运维交回企业自己

中小工厂的现实是：**本体不是建一次就完**。新设备、新物料、新工序、新班组、供应商改名，数据天天在变；若每次改本体都要找原厂排期，这套系统活不过三个月。所以这里两条做法——**让企业在自己这边把本体调成贴合自己业务的形状**（本体自定义），**数据变了本体跟着长**（本体自演进）；两条都改得可追可退。

### 本体自定义

- **类层次与具名子类（规则 + 人确认）**：从数据自动派生类层次、实体定义、具名子类候选，人逐条拍板，确认后才进本体。
- **归属类从真实本体类里选**：确认候选时，下拉里是**从 `.nt` 读出的真类**（含中文标签），不用手敲类名或 URI。
- **别名表外置**：字段中文名、枚举值、同义词都在 `config/lexicon_<kb>.json`，改本体不改代码。
- **自助建模**：CSV / 数据目录 → schema / 本体 / 词典，含目录浏览与「kb ↔ 数据目录」自动匹配（仅本机可用）。

### 本体自演进（人在环）

数据变更后**自动提候选**，人拍板后才**并入词典 + 在本体里长出一个节点**：

```
数据变更 → 自动提候选（只写「待确认区」，fail-open：出问题不影响数据同步）
         → 人拍板：确认 / 拒绝（拒绝过的记住不再提）
         → 确认：并入词典 synonym_map + 本体新增一个演化节点 + 版本 +1 + 审计留痕
         → 随时可回退：词典与演化节点一起回到某个版本
```

三道安全设计（都不是可选项）：

1. **自动只到「待确认区」**：自动提候选**只写待确认区**，绝不自动改词典、绝不自动长节点。写词典的代码路径只有两条——人确认 `confirm`、人回退 `rollback`；写演化节点的唯一入口也在 `confirm` 里。自检门逐字节验证过：跑一次自动提候选，词典文件 md5 与字节数完全不变。
2. **每次变更都留痕**：版本号单调 +1，`confirm` / `reject` / `rollback` 全写审计流水（`config/evolve_audit.jsonl`，带 `actor_kind`），历史无歧义。
3. **可回退，且词典与节点对称**：每次变更前自动存快照（`config/evolve_snapshots/<kb>/`），回退时**词典与演化节点一起**回到该版本，不留「词典里没有了、图谱里还挂着」的孤儿节点；回退本身也算一次变更（版本继续 +1），不会出现历史歧义。

为什么坚持人在环：本体一旦被改歪，整条**确定性回答链**就跟着歪（规则引擎是在本体划定的范围内做计算的）。自动提候选省的是人的力气，不是人的判断。

```bash
# 这道能力自带可重跑自检：真起服务、真跑一遍「提候选 → 人拍板并入 → 图上可见 → 回退」，
# 并且跑完把运行态逐字节还原（词典 / 演进状态 / 审计 / 快照）。
python scripts/verify_ontology_evolve.py        # 预期 PASS 23 / FAIL 0
```

前端「本体自演进」面板与此一一对应：待确认候选列表（每条可选归属类）、确认/拒绝、历史与回退。

## 落地路线：七步从零到被使用

![工厂落地路线](docs/diagrams/roadmap.svg)

从空目录到一个业务真用得上的库，是七步：建骨架 → 接入数据建模 → 配词典 → **配公理集跑推理** → 部署 → 用起来 → 运维合规。每一步都有对应工具，没有一步需要写代码。

换一个工厂只换四样东西——**数据、schema、词典、公理集**，规则引擎、推理机与检索链路一行不改。

## 快速开始

```bash
cd codes

# 1. 用公开数据集建模（UCI AI4I 预测性维护数据集，1 万行真实制造传感器数据）
python run.py setup data_ai4i/ai4i.csv ai4i

# 2. 自检「建模 → 问答」，逐题断言，答不上来退出码 1
python run.py test                       # 预期 自检结果: 3/3 通过

# 3. 自然语言问答（ai4i 实测输出）
python run.py ask "有多少台机器"            # 有 10000 个机器
python run.py ask "空气温度最高的机器"       # 最大空气温度的记录: 5146 (空气温度=304.5)
python run.py ask "刀具磨损最大的机器"       # 最大刀具磨损的记录: 5402 (刀具磨损=253.0)
```

> 问句里能用的实体名词（"机器""设备"）是建库时从**表名**生成的（`config/lexicon_<表名>.json` 的 `entity_cn2en`）。自己起表名后如果这两个词没对上，问"有多少台机器"会被当成类型值去数、答 0 —— 在词典里补一行 `"机器": "你的表名"` 即可。

### 换你自己的数据

两步，不写代码：

```bash
# 1. 自动建模（CSV → 本体 + 词典 + 约束校验），一条命令到底
python run.py setup 你的数据.csv 你的表名

# 2. 直接问：规则引擎（ontology_qa_v3）回答，确定性、零 token
python run.py ask "你的问题"
```

只想要本体文件（不生成词典/不问答）时，单独跑转换：

```bash
python csv_to_owl.py 你的数据.csv output/你的数据.nt
```

多表场景走 schema 驱动统一建模：

```bash
# 多表数据目录 + ontology_schema.json → 统一本体
python run.py setup-schema data_valve config/ontology_schema.json valve
```

没有手写 schema 时，`suggest_schema`（schema_ontology.py 内函数）从数据自动推断实体、关系和约束，无 schema 也能建模。

### 怎么验证它不是在自说自话

随仓库带一套固定评测集：8 个库、331 道题（250 道库里有答案，81 道库里根本没有这类数据）。题目和标准答案都由 CSV 确定性生成，不靠人写、不调模型。

```bash
python scripts/eval_qa.py --gen      # 生成/刷新评测集
python scripts/eval_qa.py            # 全库跑，输出逐库命中/未命中/误答/编造
python scripts/eval_qa.py --kb valve --dry   # 只看某个库的题目，不跑引擎
```

判分把四件事分开记，不合并成"准确率"：**命中** / **未命中**（诚实拒答）/ **误答**（给了答案但错）/ **编造**（说了库里没有的事）。

本机当前基线（2026-11-10 实跑，`--out` 可比对）：

| 口径 | 数值 |
|------|------|
| 可答题命中 | **250 / 250（100%）** |
| 误答 | 0 |
| 编造 | 0 |
| 无答案题正确拒答 | 81 / 81 |

逐库都是满分：ai4i 31/31、auto_parts 35/35、chem 35/35、energy_station 27/27、food 35/35、library 24/24、manufacturing 24/24、valve 39/39。

**这个 100% 该怎么读**：题目由 `--gen` 从同一批台账自动生成（标准答案由真实 CSV 算出，零人工标注），量的是"引擎能不能吃透自己建出来的库"，不等于陌生问法也满分。同一口径下 v0.5.0 是 63.2%、误答 14.4%，这轮修的是属性名解析、实体别名、状态值、计数前缀匹配、关系两跳与哈希顺序导致的答案漂移——提升来自这条链上的具体缺陷被逐个堵住，不是靠调题。

**陌生问法独立口径**（2026-11-28，`scripts/eval_qa_paraphrase.py`）：把上述题目按写死的规则确定性换说法（倒装/换量词/极值换词等），只改问法不改 golden，用同一套 `judge()` 判分。实测 116 题：可答 80/80 命中、0 误答 0 编造，无答案 36 题全部正确拒答；另有 215 题因无规则命中被跳过——真实覆盖缺口在这批里，不夸大。**这是独立诊断口径，不与 250 题混算、不进回归门**。复跑：`python scripts/eval_qa_paraphrase.py --out scripts/eval_qa_paraphrase_report.json`。

评测直接读各库已建好的本体产物（`config/kbs.json` 里 `nt` 指向的 `output/*.nt`）。阀门库用上面的 `setup-schema` 一条命令就能重建；其余库的数据目录与词典同在 `config/kbs.json` 里。

### 多数据源

`data_loader.load_table` 统一读取 CSV / JSON / SQLite / Excel，`run.py setup` 直接吃任意格式：

```bash
python run.py setup data/your.csv 表名      # CSV
python run.py setup data/your.json 表名     # JSON
python run.py setup data/your.db 表名       # SQLite（取第一个表）
python run.py setup data/your.xlsx 表名     # Excel（需 pip install openpyxl）
```

CSV / JSON / SQLite 用标准库实现，零第三方依赖。

### 厂区数据库对接

`db_loader.py` 直连厂区 ERP/数据库读表（MySQL / PostgreSQL / SQLite）。它的 CLI 只收 **DSN 串或 JSON 连接配置**，不是 `run.py setup` 的数据文件参数——`setup` 会把 JSON 当数据表读，喂连接配置会报「JSON 无数据行」：

```bash
cd codes
python db_loader.py '{"db_type":"sqlite","database":"mes.db","table":"equipment"}'
```

（`database` 换成实际库路径；SQLite 用文件路径，MySQL/PostgreSQL 填 `host` / `port` / `user` / `password` / `database`，`table` 必填。）

或在代码里取回三元组，再交给建模流程：

```python
from db_loader import load_db
name, headers, rows = load_db({"db_type": "mysql", "host": "127.0.0.1", "port": 3306,
                               "user": "root", "password": "***", "database": "mes",
                               "table": "equipment"})
```

前端「数据库接入」面板可配 MySQL/PostgreSQL 连接后一键建模。MySQL 需 `pip install pymysql`，PostgreSQL 需 `pip install psycopg2-binary`，均为可选依赖。

## 公共工业本体词典

跨行业通用的工业概念词典，让"换工厂不用重造词典"成为现实。

**内容定位**：放跨行业稳定的**领域骨架**（设备大类/故障知识/材质同义词/通用状态），不放易变的**工厂实例**（具体型号/批次/企业字段）——后者属于 per-KB 词典。

**合并机制**：问答时 `ontology_qa_v3.load_dict` 自动把 公共词典 ∪ KB词典 合并：KB 覆盖公共（工厂特殊定义优先），公共兜底 KB（KB 没有时用公共层）。一个文件、一次合并，不增加问答复杂度。

```
codes/industrial_dict/          ← 公共层（开源算法资产，纯领域知识）
├── device_types.json           设备类型 + 状态 + 同义词 + 故障 + 材质
└── (未来: fault_knowledge / process_standards / safety_compliance)
codes/industrial_dict_loader.py  ← 合并加载器（load_dict 自动调用）
```

**当前侧重**：阀门 / 精细化工 / 地球物理三大方向，从仓库内多行业 KB 的合成数据与行业标准归纳而来（当前 `codes/config/kbs.json` 注册 21 个库；`index.json` 描述的是「大行业收敛版」的合并规则）。
**扩展**：新增维度 = 在 `industrial_dict/` 加 JSON 文件，loader 自动合并。

### ⚖️ 开源边界（公共词典策略）

**开源仓库中的公共词典（00 基础 / 01 泵阀 / 02 化工 / 03 地质）用于说明公共词典的机制与结构**。**公共工业词典集后续不再开源**。

- **开源侧**：只维护**代码 + 机制 + 简单方法论**（loader / 吸收 / 导出机制、README、架构文档）。词典内容**不参与迭代、不再新增推送**。
- **服务侧**：真正的行业词典是服务企业过程中**沉淀的认知资产**，随服务持续增长（`/api/industry/absorb` 吸收企业词典 → `/api/industry/export` 导出积累）。服务侧词典**保留在服务方本地**，不推回开源。
- **数据不出厂**：服务侧沉淀的词典（含企业痕迹，且多为合成数据）**不开源**，守"数据不出厂"红线。
- 开源仓库的 00-03 词典作为**可复制的机制**保留，新增行业词典在服务侧积累，不进入开源。

## 核心概念
| 概念 | 说明 |
|------|------|
| **本体认知原子（底座）** | `core/base_agent.py`（原子智能体统一接口）+ `agents/query_agent.py` + `schema_ontology.py`（schema 驱动建模）+ `ontology_qa_v3.py`（确定性规则问答）。认知原子是整套能力的确定性底座，被 rag/事件等原子向上组合 |
| **rag 原子** | `knowledge/`（ingest/embed/store/rag）+ `graph_rag.py` + `bm25_retrieval.py` + `vector_retrieval.py`：本体引导 GraphRAG + 向量混合检索，覆盖开放式/关系/模糊问题 |
| **事件原子** | `event_bus.py`：数据变更的领域事件模型 + 订阅/发布（DATA_ADDED / METRIC_ANOMALY / THRESHOLD_EXCEEDED / TICKET_CREATED），供闭源侧监听响应 |
| **schema 驱动建模** | `schema_ontology.py`：schema 显式声明实体/关系/约束；属性语义角色（identifier/reference/measure/category/timestamp）；类型体系（Enterprise → BusinessObject → 域类 → 实体）；validate 约束校验；traverse 跨域图遍历；build_graph 跨表统一实例图；to_nt 输出标准 N-Triples |
| **词典驱动** | 字段中文名、枚举值、状态词全部外置在 lexicon JSON。问答逻辑不绑定具体词表，换领域只换词典 |
| **建库自动映射** | `_build_lexicon` 自动生成 entity_cn2en（实体计数映射）+ numeric_fields（极值字段）+ type_cn2en + synonym_map（同义词）。换任何行业建库即生成查询映射，无需硬编码 |
| **规则引擎** | `ontology_qa_v3.py`：数量/极值/平均/总和/范围/过滤计数/反查/分组/列出/TopN 等通用模板，确定性执行，零 token |
| **公理集与推理机** | `axiom_reason.py` + `axiom_service.py`：跨行业种子按数据里真实的边生成公理集；六类公理（继承/域值域/属性链/单值/不相交/业务规则）前向链跑到不动点，每条新事实带 justification；公理候选的 `structured` 附可读 `path` / `implies`，前端和 API 能直接显示推理路径；问答只在问法命中 `ask.terms` 且找到实体时才接管 |
| **逻辑推理桥** | `logical_qa.py`：LLM 转逻辑查询 → 确定性执行器，覆盖多步推理的开放式问题而不失确定性 |
| **本体引导 GraphRAG** | `graph_rag.py`：规则 miss 后，问题匹配本体关系时沿关系路径扩展种子（find_seeds），子图检索 + LLM 生成 |
| **向量混合检索** | `bm25_retrieval.py`（BM25 稀疏）+ `vector_retrieval.py`（本地向量 nomic-embed-text）RRF 融合，语义模糊查询命中，embedding 失败回落不阻塞。另有可选的 `PersistentBM25Index`（SQLite FTS5 落盘、内容 hash 失效、异常 fail-open 降级内存版）；默认仍用内存版，需显式调用才启用 |
| **检索容错** | 材质/单位/类型同义词扩展。问"不锈钢"能命中 CF8/CF8M/304/1Cr18Ni9Ti 等牌号 |
| **证据溯源** | `/api/ask` 返回 evidence：命中实体、属性、数值，前端逐条展示"为什么是这个答案" |
| **模型配置** | `model_config.json`：云端 DeepSeek + 本地 Ollama + 向量模型统一配置，api_key 脱敏，可增删改/设 active |
| **原子化组装** | 认知/rag/事件等原子通过统一接口与 REST 端点向外暴露，可被闭源侧编排器按需组合调度 |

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

![系统级架构设计](docs/diagrams/architecture.svg)
![数据走向逻辑](docs/diagrams/dataflow.svg)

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

## Web 前端

`web/` 是 Svelte5 + Vite 的完整应用，浅色工业风。CSV 上传 → 本体建模 → 自然语言问答 → 知识图谱结构图 → 分析看板，全流程可视化。前端展示证据溯源（答案为什么是这个数）、结构化答案、迷你 KPI 卡片、诊断式看板，logo 区显示代码版本。另含**本体自演进面板**：待确认候选（每条可选归属类）、确认/拒绝、历史与回退（版本号、已拒绝数、「回退到上一版」），以及**公理与推理面板**：改公理集、跑推理、试问（`AxiomPanel.svelte`）。

```bash
cd web
npm install
npm run build
npm start            # http://localhost:3001
```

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

历史地板（v0.5.0，已不再写在基线文件里，留在这里作对照）：命中率 **63.2%（158/250）**、未命中 22.4%、**误答率 14.4%**、**编造 0**（无答案 81 题中正确拒绝 40；10-02 起的判分口径「去假命中」把原先算命中的 4 条回归为未命中，故未命中率上升而不是能力退化）。误答率曾是最大短板。

> `scripts/eval_qa_baseline.json` 现在存的是 **v0.6.0（2026-11-10 复核）** 的实测：250/250、误答 0、编造 0、空答 0、无答案 81 题全部正确拒答。它由 `run_all_gates.py` 的回归门自动落盘，**不要手改**——它就是这个门要比对的参照物。逐 KB 分维度明细在 `per_kb.<kb>.by_category`。

> 口径说明：该基线是 `ontology_qa_v3.answer` 的 in-process 口径（规则 + 本体这一确定性地基），**不含** LLM 润色 / 文档 RAG 融合 / GraphRAG 与混合检索兜底层。

**二十九道自检门**（一把跑全部门，纯标准库，各门自起临时端口并收尾）：

```bash
python scripts/run_all_gates.py          # 全部 29 门（含 4 个最慢的评测/度量门）
python scripts/run_all_gates.py --fast   # 跳过慢门，25 门
```

门目：KB 注册表与词典分层 · 商用加固（鉴权/方言/审计链）· 编排上半截 · 问答信封与未命中 · 实例名直查回归 · 模型建议层 · 证据链判定层 · 证据扩展环（O-SAG2）· 记忆端结构化取据接口 · 三段候选进 fusion（空转门）· 检索侧重排（A/B 零回归）· 原文证据可回溯（full_text/quote）· 证据量尺（对外白名单语料 G1~G5）· 本体语义桥 · 本体桥类型约束 · 本体自演进（人在环：候选不污染词典 / 人拍板并入 / 幂等 / 回退对称 / 现场逐字节还原）· 演进确认只认待确认区 · 本体 IRI 完整性 · 本体建模坑 lint · SHACL 实例校验 · 词典碎片与跨库对齐 · 本体检查（5 类核查·打分制）· 本体逻辑一致性 · 边界自检（甲方痕迹/依赖）· 仓库单测（pytest）· 问答评测基线（回归门）· CQ 基线 · 留出域泛化 · OQuaRE 结构度量。

> 2026-12-10 实测：pytest **267 项全过 + 2 项 skip**、全门 **29 门全绿**、边界自检 0 违规。
> 提醒一句：在带「批量删除确认」的系统级守卫下跑，pytest 跑完后的临时目录清理会被拦，该门会返回非 0——测试本身是全过的（用 `--junitxml` 可以核实 0 失败）。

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

## 设计原则

1. **建模是桥不是终点**：让模型懂领域，别为建模而建模
2. **规则兜底 + LLM 泛化**：确定性走规则，模糊走 LLM
3. **泛化靠外置**：词典、schema、字段映射全是配置，换领域只换配置
4. **原子化单一职责**：本体认知 / rag / 事件原子各自只做一件事，可组合、可替换
5. **开源算法原子层 + 闭源编排**：算法原子开源可自部署，被闭源编排层按需调度，数据不出厂
6. **零依赖可部署**：核心路径纯标准库，能带到任何现场
7. **本体可运维、且人在环**：本体必须能被企业自己改（自定义 + 自演进），但自动只到「待确认区」——并入词典、长节点一律人拍板；每次变更版本 +1、全程留痕、词典与演化节点可一起回退
8. **宁可少推，也不推错**：公理端点对不上就跳过并记账，撞到矛盾只报告不改既有状态，种子认不出的行业给空公理集加一条跳过原因。推理产物单独落盘，不回头污染本体文件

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

## 一键启动

```bash
./start.sh     # Linux / macOS / Git-Bash：装依赖 → 构建 Web → 启动 api_server
start.bat      # Windows
```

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
- **鉴权**：严格鉴权开关（`FOOD_STRICT_AUTH`）**默认关闭**——默认部署下本体结构与图端点仍可匿名读；多进程/多实例部署下，令牌吊销名单与限速计数为本地状态文件，**多实例不共享**；MySQL/PostgreSQL 行级隔离**只有代码、未在真库验证**；LDAP 适配器仅为接口占位（未实现）；SSO 只落地 JWT 直验（HS256 / RS256），未做完整 OAuth2 授权码流程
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

[![GitHub stars](https://img.shields.io/github/stars/data3oil/factory-ontology?style=social)](https://github.com/data3oil/factory-ontology) ⬅️ 点这里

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
