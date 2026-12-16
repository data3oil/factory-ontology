# README 分节：建模与运维

> 2026-12-15 README 瘦身时从 `README.md` 移出的长节。[返回 README](../README.md)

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

> 设计与踩坑记录见 [本体公理集与小型推理机](本体公理集与小型推理机-20261110.md)。那篇里还记着推理机第一次跑就撞出来的三个导出器问题（销售→产品的 30 条边全悬空、`sells` 的 domain/range 写成同一个类、`usesRawMaterial` 的 domain 不是 schema 里那个类）——它们不是推理机造成的，是一直在那儿没人看见。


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
