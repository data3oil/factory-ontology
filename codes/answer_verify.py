# -*- coding: utf-8 -*-
"""answer_verify.py — 生成式答案的出口校验（先校验，再放行；不合格就拒答）

为什么要有它：
  规则路径是确定性的，错的概率来自代码；生成式路径（模型润色规则答案、
  GraphRAG 依据子图作答）错的方式不一样——它会补出上下文里没有的数字和编号。
  这类错误用户看不出来，因为答案读起来很顺。

口径（只看可机械判定的两件事，不做语义判断，避免误杀）：
  1) 数字：答案里出现的每个数字，上下文里必须有（允许格式化差异，如 12 与 12.0）
  2) 编号：答案里出现的编号（B001 / RM008 / Z41H-16C 这种字母数字串）必须在上下文里
  任何一条不满足 → 不放行。返回原因，由调用方决定拒答还是回落到确定性答案。

用法：
    from answer_verify import verify
    ok, reasons = verify(generated_text, context_text)
"""
from __future__ import annotations

import re

# 编号：字母开头、含数字的串（含型号里的连字符），以及纯 "B001" 这类
_RE_CODE = re.compile(r"[A-Za-z]{1,4}[-_]?\d{1,6}")
# 数字：整数或小数；不抓编号里的数字（先剔除编号再找数字）
_RE_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _norm_num(s: str) -> str:
    """数值归一：12.0 / 12.00 / 12 视作同一个。"""
    try:
        v = float(s)
    except (TypeError, ValueError):
        return s
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return ("%.6f" % v).rstrip("0").rstrip(".")


def _numbers(text: str) -> set:
    t = _RE_CODE.sub(" ", text or "")          # 去掉编号，剩下的才是"数字"
    return {_norm_num(m.group(0)) for m in _RE_NUM.finditer(t)}


def _codes(text: str) -> set:
    return {m.group(0).upper() for m in _RE_CODE.finditer(text or "")}


def verify(answer: str, context: str) -> tuple[bool, list]:
    """返回 (是否放行, 原因列表)。空答案直接放行（由调用方按"没答案"处理）。"""
    ans = (answer or "").strip()
    if not ans:
        return True, []
    reasons = []
    extra_nums = sorted(_numbers(ans) - _numbers(context))
    if extra_nums:
        reasons.append("答案里的数字不在证据里：%s" % "、".join(extra_nums[:6]))
    extra_codes = sorted(_codes(ans) - _codes(context))
    if extra_codes:
        reasons.append("答案里的编号不在证据里：%s" % "、".join(extra_codes[:6]))
    return (not reasons), reasons
