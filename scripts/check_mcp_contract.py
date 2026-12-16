#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP tools/list 契约门（2026-12-15）。

钉三件事，防止以后静默改坏：
  1. initialize.serverInfo.version 与 codes/run.py 的 __version__ 一致（不再写死 0.1）；
  2. tools/list 恰有 ask / trace_forward / trace_reverse / stats 四个工具，不多不少；
  3. 每个工具的 inputSchema 形状（type/properties/required）与期望逐字段一致。

不依赖 MCP SDK、不连服务、只读 JSON 契约：直接 import mcp_server 调 _handle。
纯标准库，CI 可跑。退出码 0=全通过，1=有偏差。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))

EXPECTED = {
    "ask": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]},
    "trace_forward": {"type": "object", "properties": {"batch": {"type": "string"}}, "required": ["batch"]},
    "trace_reverse": {"type": "object", "properties": {"raw": {"type": "string"}}, "required": ["raw"]},
    "stats": {"type": "object", "properties": {}},
}

fails = []


def app_version():
    with open(os.path.join(ROOT, "codes", "run.py"), encoding="utf-8") as f:
        m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', f.read())
    return m.group(1) if m else None


def main():
    import mcp_server as m

    init = m._handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    got_ver = init["result"]["serverInfo"]["version"]
    want_ver = app_version()
    if got_ver != want_ver:
        fails.append("版本不一致: serverInfo=%r, run.py=%r" % (got_ver, want_ver))
    else:
        print("版本 OK:", got_ver)

    listed = m._handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tools = listed["result"]["tools"]
    got_names = [t["name"] for t in tools]
    if sorted(got_names) != sorted(EXPECTED):
        fails.append("工具名集合不符: 实际=%r 期望=%r" % (got_names, sorted(EXPECTED)))
    else:
        print("工具名 OK:", got_names)

    by_name = {t["name"]: t for t in tools}
    for name, want_schema in EXPECTED.items():
        if name not in by_name:
            continue
        got_schema = by_name[name].get("inputSchema")
        if got_schema != want_schema:
            fails.append("inputSchema 不符 [%s]: 实际=%r 期望=%r" % (name, got_schema, want_schema))
        else:
            print("inputSchema OK:", name)

    if fails:
        for f in fails:
            print("FAIL:", f, file=sys.stderr)
        print("MCP CONTRACT FAIL (%d)" % len(fails), file=sys.stderr)
        return 1
    print("MCP CONTRACT OK (4 tools)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
