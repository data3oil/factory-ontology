#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""答案出口校验门 + 中文分词分支门（纯标准库，不起服务）。

判据：
  A 生成答案里多出证据中没有的数字 → 必须拒
  B 生成答案里改错/新增编号（B001→B002）→ 必须拒
  C 数字只是格式差异（12 / 12.0）→ 必须放行，不误杀
  D 空答案 → 放行（由调用方按"没答案"处理）
  E 分词：装了 jieba 走词级并保留单字；没装回落到单字+双字，两者都不许空

用法：python scripts/verify_answer_verify.py   （退出码 0 = 全过）
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODES = os.path.join(ROOT, "codes")
sys.path.insert(0, CODES)

from answer_verify import verify                    # noqa: E402
import bm25_retrieval as bm                         # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ("" if cond else "  " + str(detail)))
    if not cond:
        FAILS.append(name)


CTX = "设备 数控车床 功率 22.0 批次 B001 数量 43"


def main():
    print("A 编造数字")
    ok, why = verify("数控车床功率 22 kW，另有 3 台备用。", CTX)
    check("数字 3 不在证据里被拒", not ok, why)
    check("给出了可读原因", bool(why) and "3" in why[0], why)

    print("B 编号被改")
    ok, why = verify("批次 B002 的数量是 43", CTX)
    check("B002 不在证据里被拒", not ok, why)
    ok, _ = verify("批次 B001 的数量是 43", CTX)
    check("原编号 B001 放行", ok)

    print("C 格式差异不误杀")
    ok, why = verify("功率是 22 千瓦", CTX)
    check("22 与 22.0 视为同一个数", ok, why)

    print("D 空答案")
    ok, _ = verify("", CTX)
    check("空答案放行", ok)

    print("E 分词分支")
    toks = bm.tokenize("阀门的密闭性能")
    check("分词结果非空", bool(toks), toks)
    check("保留中文单字（新词兜底）", "阀" in toks, toks)
    if bm._jieba() is not None:
        check("jieba 已装：输出含多字词", any(len(t) > 1 and "\u4e00" <= t[0] <= "\u9fff" for t in toks), toks[:12])
    else:
        check("未装 jieba：回落到双字", "阀门" in toks, toks[:12])

    print("结果：", "全绿" if not FAILS else "失败 %d 项 %s" % (len(FAILS), FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
