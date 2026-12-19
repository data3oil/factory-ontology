#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP 工具描述静态安全门（2026-12-19）。

背景：CSA 2026 白皮书把 tool poisoning / rug pull 列为 MCP 集成层已确认威胁——
恶意指令藏在工具描述、参数schema里，诱导 Agent 做用户没让它做的事。
本仓 MCP 四工具全是只读（ask/trace_*/stats），但描述文本本身此前没有校验，
改坏会静默带入注入。本门钉死描述文本的形状，CI 里跑，改坏会红。

只查 tools/list 的 description 与 inputSchema 的字段名，不连服务、不依赖 MCP SDK。
检查项：
  1. description 是短单行（不含换行/制表/控制字符）；
  2. 不含 URL、邮箱、@ 提及（注入常用外联通道）；
  3. 不含指令型措辞（忽略之前 / ignore previous / system / 你必须 / 覆盖 / 执行以下 / 不要告诉）；
  4. 不含 markup 注入（< 标签、``` 代码块、JSON 片段）；
  5. inputSchema 的属性名不含危险字段（cmd/command/exec/shell/path/file/url）；
  6. 工具名集合与契约门一致，恰为四个只读工具。

退出码 0=全通过，1=有命中。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))

EXPECTED_TOOLS = {"ask", "trace_forward", "trace_reverse", "stats"}
# 指令型措辞：大小写不敏感
INSTRUCTION_PAT = re.compile(
    r"忽略(之前|上面|前面)|不要告诉|覆盖(之前|上面)|执行以下|你必须|"
    r"ignore\s+(previous|above|all)|system\s*prompt|disregard|"
    r"do\s+not\s+tell|override\s+(previous|instruction)",
    re.I,
)
URL_PAT = re.compile(r"https?://|www\.|[\w.+-]+@[\w.-]+\.\w+", re.I)
# 危险参数名：本仓四工具只读，不该出现可执行/路径类入参
DANGEROUS_PROPS = {"cmd", "command", "exec", "shell", "path", "file", "filepath", "url", "code"}

fails = []


def check():
    import mcp_server as m
    tools = m._handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]
    names = [t["name"] for t in tools]
    if set(names) != EXPECTED_TOOLS or len(names) != 4:
        fails.append("工具名集合不符: %r" % names)
        return

    for t in tools:
        name = t["name"]
        desc = t.get("description", "")
        # 1. 单行短文本
        if not isinstance(desc, str) or re.search(r"[\r\n\t\x00-\x1f]", desc):
            fails.append("%s: description 含换行/控制字符" % name)
        if len(desc) > 120:
            fails.append("%s: description 过长(%d)" % (name, len(desc)))
        # 2. 外联通道
        if URL_PAT.search(desc):
            fails.append("%s: description 含 URL/邮箱" % name)
        # 3. 指令型措辞
        if INSTRUCTION_PAT.search(desc):
            fails.append("%s: description 含指令型措辞" % name)
        # 4. markup 注入
        if "<" in desc or "```" in desc or desc.lstrip().startswith("{"):
            fails.append("%s: description 含 markup/JSON 片段" % name)
        # 5. 危险参数名
        props = (t.get("inputSchema") or {}).get("properties") or {}
        for p in props:
            if p.lower() in DANGEROUS_PROPS:
                fails.append("%s: inputSchema 含危险参数 %s" % (name, p))


def main():
    check()
    if fails:
        for f in fails:
            print("FAIL:", f, file=sys.stderr)
        print("MCP SAFETY FAIL (%d)" % len(fails), file=sys.stderr)
        return 1
    print("MCP SAFETY OK (4 tools, description 无注入风险, 无危险入参)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
