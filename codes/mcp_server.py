#!/usr/bin/env python3
"""mcp_server.py — 轻量 MCP (Model Context Protocol) server（纯标准库零依赖）

暴露 factory-ontology 知识库给任意 MCP-native AI agent：问答/溯源/统计/导出。
AI 原生：任何支持 MCP 的 agent（Claude/Cursor/自研等）都能调用本工厂知识库。

协议：MCP over stdio，JSON-RPC 2.0（最小实现，无需 mcp SDK）。
支持：initialize, tools/list, tools/call。

用法：
    python mcp_server.py <KB环境变量>   # 或直接跑，默认 food
工具（tools/list 实际暴露四个，与下列清单一一对应）：
    ask           自然语言问答(复用规则→逻辑→GraphRAG→BM25→miss 链路)
    trace_forward 正向溯源(批次→原料)
    trace_reverse 反向溯源(原料→受影响批次/产品)
    stats         知识库统计

边界（2026-12-15 写清，不假设已通用）：当前溯源工具与 IRI 前缀仍是 food 专用
（Food_* 硬编码）；`FOOD_KB` 可切库名，但 trace_* 对非 food 库返回空结果。
版本与 api_server / 前端同源，读 codes/run.py 的 __version__，不在此另写死。
"""
import sys
import json
import os
import importlib.util

from qa_constants import MISS_ANSWER  # 未命中哨兵单一真相源(B3 收口)

# ── 复用核心逻辑：加载 KB 数据（与 api_server 一致）──
def _load_ontology():
    import ontology_qa_v3 as v3
    # KB 环境变量（多租户，同 api_server）
    kb = os.environ.get("FOOD_KB", "food")
    import pathlib
    ROOT = pathlib.Path(__file__).parent
    NT = ROOT / "output" / f"{kb}.nt"
    NT.parent.mkdir(exist_ok=True)
    import graph_rag as gr

    def _nt_valid(p):
        """信任缓存前校验本体完整(含跨表对象属性)。缺失=被污染/损坏, 需重建。
        与 api_server._has_required_relations 同口径——防止脏/桩 nt 被当有效消费。"""
        if not os.path.exists(str(p)):
            return False
        try:
            txt = open(p, encoding="utf-8").read()
            return all(r in txt for r in ("#produces", "#belongsToBatch", "#usesRawMaterial"))
        except Exception:
            return False

    if not _nt_valid(NT):
        # 缓存缺失/无效(被污染或桩文件)时重建。
        # mcp 是 food 专用(工具/溯源前缀硬编码 Food_*), 重建必须产 Food_* 前缀。
        # 走 multi_table 的 tables+rels dict 形式(与 api_server._ensure_food_ontology 同源一致);
        # 不用 config/ontology_schema.json——那是 valve-factory-ontology, 产 Valve_* 前缀,
        # 与 food 语义及本模块 Food_* 前缀错配, 会导致重建后溯源仍空(历史根因)。
        import multi_table as mt
        # 数据目录在 2026-09 重组过：food 系列 CSV 从 data/ 迁到 data_food/。
        # 按"哪边有 food_products.csv 用哪边"选，避免再硬编码一个会漂的路径。
        DATA = next((p for p in (ROOT / "data_food", ROOT / "data")
                     if (p / "food_products.csv").exists()), ROOT / "data_food")

        def _load(t):
            return mt.load_table(os.path.join(str(DATA), f"{t}.csv"))

        _tables = {}
        for t, idc in [("food_products", "id"), ("food_raw_materials", "id"),
                       ("food_batches", "id"), ("food_batch_ingredient", "batch_id"),
                       ("food_qc", "id"), ("food_equipment", "id")]:
            n, h, rows = _load(t)
            _tables[n] = {"headers": h, "rows": rows, "id_col": idc}
        _rels = {
            "food_batches": {"product_id": {"target_class": "Food_products",
                                            "rel": "http://food.example/ontology#produces", "label": "生产产品"}},
            "food_batch_ingredient": {
                "batch_id": {"target_class": "Food_batches",
                             "rel": "http://food.example/ontology#belongsToBatch", "label": "属于批次"},
                "raw_id": {"target_class": "Food_raw_materials",
                           "rel": "http://food.example/ontology#usesRawMaterial", "label": "使用原料"}},
        }
        mt.build_nt(_tables, _rels, str(NT))
    graph, labels, vi, rev = gr.build_graph(str(NT))
    # 词典：优先 kbs.json 的 lexicon 字段，其次 FOOD_LEX 环境变量，最后按文件名约定
    import json as _json
    _lex = "lexicon_food_products.json"
    try:
        _kb = _json.load(open(ROOT / "config" / "kbs.json", encoding="utf-8"))
        _entry = _kb.get(kb) or (_kb.get("kbs") or {}).get(kb) or {}
        _lex = _entry.get("lexicon", _lex)
    except Exception:
        pass
    _lex = os.environ.get("FOOD_LEX", str(ROOT / "config" / _lex))
    D = v3.load_dict(_lex)
    QDATA = v3.build_data(v3.parse_nt(str(NT)), D)
    return gr, v3, graph, D, QDATA, str(NT)


gr, v3, GRAPH, DICT, QDATA, NT = _load_ontology()

# BM25 混合检索（惰性）
_BM = None


def _bm():
    global _BM
    if _BM is None:
        from bm25_retrieval import BM25Index
        try:
            _BM = BM25Index.from_graph(GRAPH)
        except Exception:
            _BM = None
    return _BM


def _ask(question: str) -> dict:
    """完整问答链路：规则 → 逻辑桥 → GraphRAG → BM25 混合 → miss。

    2026-12-15：规则分支改用 answer_envelope，让每个答案自带可回溯 evidence
    （与 /api/ask 同一信封口径）。老 answer() 字符串接口不动，只在这里换调用。
    """
    # 1 规则（带证据信封，未命中由 envelope 的 hit/detail 判定）
    env = v3.answer_envelope(question, QDATA, DICT)
    if env.get("hit"):
        return {"mode": "rule", "answer": env["answer"], "hit": True,
                "evidence": env.get("evidence") or [], "confidence": env.get("confidence")}
    # 2 逻辑桥
    try:
        import logical_qa
        lres = logical_qa.answer(question, QDATA, DICT)
        if lres:
            return {"mode": "logical", "answer": lres[0]}
    except Exception:
        pass
    # 3 GraphRAG
    gans, ctx = gr.answer_graph(question, NT, depth=2, max_nodes=40, lexicon=DICT)
    if not gans.startswith("[图检索]"):
        return {"mode": "graphrag", "answer": gans}
    # 4 BM25 混合检索（稀疏补充，提升召回）
    bm = _bm()
    if bm:
        hits = bm.search(question, top_k=3, min_score=4.0)
        if hits:
            ents = "、".join(h["entity"] for h in hits)
            return {"mode": "bm25", "answer": f"找到相关实体: {ents}", "hits": hits}
    return {"mode": "miss", "answer": "抱歉，暂未理解该问题"}


def _forward_trace(batch: str) -> dict:
    """批次 → 产品 + 原料。

    2026-12-15 修复：usesRawMaterial 并不挂在批次节点上，而是挂在
    Food_batch_ingredient_<batch> 这个 junction 上（与 _reverse_trace 同构）。
    旧实现只扫批次的直接边，materials 永远为空；现按 junction.belongsToBatch
    定位真实批次，再从 junction.usesRawMaterial 取原料，批次自身 produces 取产品。
    """
    import graph_rag as _gr
    result = {"batch": batch, "products": [], "materials": []}

    def _vals(v):
        return v if isinstance(v, list) else [v]

    for node, props in GRAPH.items():
        tail = _gr.tail(node)
        # 批次自身：produces → 产品（保留 productRef 兼容老数据）
        if tail.startswith("Food_batches_") and tail.endswith(batch):
            for rel, vals in props.items():
                if _gr.tail(rel) in ("produces", "productRef"):
                    result["products"].extend(_gr.tail(v) for v in _vals(vals))
        # junction：usesRawMaterial → 原料（必须经 belongsToBatch 对上本批次）
        if tail.startswith("Food_batch_ingredient_"):
            in_batch = any(_gr.tail(v).endswith(batch)
                           for rel, vals in props.items()
                           if _gr.tail(rel) == "belongsToBatch" for v in _vals(vals))
            if not in_batch:
                continue
            for rel, vals in props.items():
                if _gr.tail(rel) == "usesRawMaterial":
                    result["materials"].extend(_gr.tail(v) for v in _vals(vals))
    result["products"] = list(dict.fromkeys(result["products"]))
    result["materials"] = list(dict.fromkeys(result["materials"]))
    return result


def _reverse_trace(raw: str) -> dict:
    import graph_rag as _gr
    result = {"raw": raw, "batches": [], "products": []}
    target = f"Food_raw_materials_{raw}"  # RM008 → Food_raw_materials_RM008
    # 溯源链: RM008 →(被 usesRawMaterial 消耗的 junction)→ junction.belongsToBatch 得真实批次 → 批次.produces 得产品
    for node, props in GRAPH.items():
        if not _gr.tail(node).startswith("Food_batch_ingredient_"):
            continue  # 只看 junction 实体
        uses = [gr_val for rel, vals in props.items() if _gr.tail(rel) == "usesRawMaterial"
                for gr_val in (vals if isinstance(vals, list) else [vals])]
        if not any(_gr.tail(u) == target for u in uses):
            continue
        # 该 junction 属于哪个真实批次
        for rel, vals in props.items():
            if _gr.tail(rel) != "belongsToBatch":
                continue
            for v in (vals if isinstance(vals, list) else [vals]):
                real_batch_tail = _gr.tail(v)  # Food_batches_B005
                result["batches"].append(real_batch_tail)
                # 在 GRAPH 里找该真实批次的 produces → 产品
                for n2, p2 in GRAPH.items():
                    if _gr.tail(n2) != real_batch_tail:
                        continue
                    for r2, v2 in p2.items():
                        if _gr.tail(r2) != "produces":
                            continue
                        for vv in (v2 if isinstance(v2, list) else [v2]):
                            result["products"].append(_gr.tail(vv))
    result["batches"] = list(dict.fromkeys(result["batches"]))
    result["products"] = list(dict.fromkeys(result["products"]))
    return result


def _stats() -> dict:
    import graph_rag as _gr
    return {
        "entities": len(GRAPH),
        "products": sum(1 for k in GRAPH if _gr.tail(k).startswith("Food_products_")),
        "batches": sum(1 for k in GRAPH if _gr.tail(k).startswith("Food_batches_")),
        "raw": sum(1 for k in GRAPH if _gr.tail(k).startswith("Food_raw_materials_")),
    }


TOOLS = [
    {"name": "ask", "description": "自然语言问答工厂知识库", "inputSchema": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}},
    {"name": "trace_forward", "description": "正向溯源: 批次号→原料", "inputSchema": {"type": "object", "properties": {"batch": {"type": "string"}}, "required": ["batch"]}},
    {"name": "trace_reverse", "description": "反向溯源: 原料编号→受影响批次/产品", "inputSchema": {"type": "object", "properties": {"raw": {"type": "string"}}, "required": ["raw"]}},
    {"name": "stats", "description": "知识库统计", "inputSchema": {"type": "object", "properties": {}}},
]


def _server_version():
    """版本单一事实源 = codes/run.py 的 __version__（同 api_server._read_app_version）。"""
    try:
        import re as _re
        with open(os.path.join(os.path.dirname(__file__), "run.py"), encoding="utf-8") as f:
            m = _re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', f.read())
            return m.group(1) if m else "0.0.0"
    except Exception:
        return "0.0.0"


def _handle(req: dict) -> dict:
    mid = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid,
                "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "factory-ontology-mcp", "version": _server_version()}}}
    if method == "notifications/initialized":
        return None  # 无响应
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "ask":
                out = _ask(args.get("question", ""))
            elif name == "trace_forward":
                out = _forward_trace(args.get("batch", ""))
            elif name == "trace_reverse":
                out = _reverse_trace(args.get("raw", ""))
            elif name == "stats":
                out = _stats()
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"未知工具: {name}"}}
            return {"jsonrpc": "2.0", "id": mid,
                    "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"未知方法: {method}"}}


def main():
    """stdio JSON-RPC 循环。"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = _handle(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
