#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_evidence_chain.py — 证据链判定层自检门（P0 诊断层，2026-12-03）。

背景
----
`codes/evidence_chain.py` 与 `model_advisory.attach_evidence_chain` 构成证据链
诊断层：默认关闭、只挂 advisory、绝不改 answer/hit。但该层此前**没有任何门覆盖**
（20 门 / 261 单测均测不到），一次配置漂移或越权改动可以静默通过全部门。

本门把该层的既有行为用断言固定下来，不引入新行为、不改判定逻辑：

1. 默认态：未设 FACTORY_EVIDENCE_CHAIN 时 judge() 返回 None，挂载层原样返回入参；
2. 启用态三态判定：accepted(high) / accepted(medium) / escalated(low) 各自命中条件；
3. 不判定边界：无答案、no_basis、无证据、evidence 非 list 一律返回 None；
4. 输入容错：coverage 为数字字符串时按数值处理（记录当前行为，不判断对错）；
5. 红线：chain 无论携带什么字段，都不得污染顶层 answer / hit / evidence；
6. 契约形状闸：chain 自带 answer/hit 视为越权，整条丢弃并写 advisory_error；
7. 只读性：judge() 不修改入参，挂载层不修改既有 answer/hit/evidence/coverage。

注：形状闸（2026-12-03 加固）补的是原红线闸的盲区——原闸只比对挂载前后
result 的 answer/hit，chain 自带同名字段会绕过。现在字段出现即拒绝，异常
显式可见。judge() 字段白名单使正常路径不受影响，门内亦断言合法 chain 不误杀。

用法：
  <python> scripts/verify_evidence_chain.py
退出码：全通过 0；任一断言失败 1（逐条打印，不静默）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODES = os.path.join(ROOT, "codes")
if CODES not in sys.path:
    sys.path.insert(0, CODES)

import evidence_chain as ec                          # noqa: E402
from model_advisory import attach_evidence_chain     # noqa: E402

FAILS = []


def _fail(section, msg):
    FAILS.append((section, msg))


def _check(section, cond, msg):
    if not cond:
        _fail(section, msg)


def _env_restore(name, value):
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


def check_default_off():
    """默认关闭：judge 返回 None，挂载层逐字段原样。"""
    old = os.environ.get(ec.ENV_ENABLE)
    try:
        os.environ.pop(ec.ENV_ENABLE, None)
        _check("默认态", ec.enabled() is False, "未设开关时 enabled() 应为 False")
        result = {
            "answer": "共有 6 种", "hit": True,
            "evidence": [{"value": "6", "source": "rule"}],
            "coverage": 1.0, "mode": "rule",
        }
        snapshot = dict(result)
        _check("默认态", ec.judge(result) is None, "未设开关时 judge() 应返回 None")
        # 挂载层不读环境变量：是否计算 chain 由调用方决定。
        # chain 为 None/空时原样返回；非空 chain 则只挂 advisory（见 check_mount_readonly）。
        attached = attach_evidence_chain(result, None)
        _check("默认态", attached is result, "chain 为 None 时挂载层应原样返回入参对象")
        _check("默认态", result == snapshot, "默认态不得修改入参")
    finally:
        _env_restore(ec.ENV_ENABLE, old)


def check_three_states():
    """启用态：三态判定各自命中当前既定条件。"""
    old = os.environ.get(ec.ENV_ENABLE)
    try:
        os.environ[ec.ENV_ENABLE] = "1"
        _check("启用态", ec.enabled() is True, "开关=1 时 enabled() 应为 True")

        # accepted/high：确定性来源 + 覆盖率>=0.9 + 至少一条证据出现在答案中
        high = ec.judge({
            "answer": "共有 6 种阀门产品",
            "evidence": [{"value": "6", "entity": "阀门", "source": "rule", "rule_id": "r1"}],
            "coverage": 1.0, "mode": "rule",
        })
        _check("三态", isinstance(high, dict) and high.get("state") == "accepted",
               "确定性来源+覆盖率达标+证据在答案中 → accepted")
        _check("三态", high and high.get("confidence") == "high",
               "高置信分支 confidence 应为 high")
        _check("三态", high and high.get("linked") == 1 and high.get("total") == 1,
               "高置信分支 linked/total 应为 1/1")

        # accepted/medium：有证据出现在答案中，但来源非规则或覆盖率不足
        medium = ec.judge({
            "answer": "共有 6 种阀门产品",
            "evidence": [{"value": "6", "source": "graph"}],
            "coverage": 0.4, "mode": "graph",
        })
        _check("三态", isinstance(medium, dict) and medium.get("state") == "accepted",
               "有证据在答案中但来源/覆盖率不足 → accepted")
        _check("三态", medium and medium.get("confidence") == "medium",
               "中置信分支 confidence 应为 medium")

        # escalated/low：证据未出现在答案文本中
        low = ec.judge({
            "answer": "共有 6 种阀门产品",
            "evidence": [{"value": "99", "source": "rule"}],
            "coverage": 1.0, "mode": "rule",
        })
        _check("三态", isinstance(low, dict) and low.get("state") == "escalated",
               "证据未出现在答案中 → escalated")
        _check("三态", low and low.get("confidence") == "low",
               "升级分支 confidence 应为 low")
        _check("三态", low and "复核" in (low.get("reason") or ""),
               "升级分支 reason 应提示人工复核")
    finally:
        _env_restore(ec.ENV_ENABLE, old)


def check_skip_boundaries():
    """不判定边界：无答案 / no_basis / 无证据 / evidence 类型不对。"""
    old = os.environ.get(ec.ENV_ENABLE)
    try:
        os.environ[ec.ENV_ENABLE] = "1"
        cases = [
            ("无答案", {"answer": "", "evidence": [{"value": "6"}], "mode": "rule"}),
            ("no_basis", {"answer": "共有 6 种", "no_basis": True,
                          "evidence": [{"value": "6"}], "mode": "rule"}),
            ("无证据", {"answer": "共有 6 种", "evidence": [], "mode": "rule"}),
            ("evidence非list", {"answer": "共有 6 种", "evidence": {"value": "6"},
                                "mode": "rule"}),
            ("入参非dict", "not a dict"),
        ]
        for name, result in cases:
            _check("边界", ec.judge(result) is None,
                   "%s 时 judge() 应返回 None（诚实不判定）" % name)
    finally:
        _env_restore(ec.ENV_ENABLE, old)


def check_input_tolerance():
    """输入容错：coverage 数字字符串按数值处理（固定当前行为）。"""
    old = os.environ.get(ec.ENV_ENABLE)
    try:
        os.environ[ec.ENV_ENABLE] = "1"
        out = ec.judge({
            "answer": "共有 6 种",
            "evidence": [{"value": "6", "source": "rule"}],
            "coverage": "0.95", "mode": "rule",
        })
        _check("容错", isinstance(out, dict) and out.get("coverage") == 0.95,
               "coverage 为数字字符串时应转成浮点并记录")
        _check("容错", isinstance(out, dict) and out.get("state") == "accepted",
               "数字字符串 coverage 达标时应走 accepted 分支")
    finally:
        _env_restore(ec.ENV_ENABLE, old)


def check_redline():
    """红线：chain 携带越权字段时，顶层 answer/hit/evidence 绝不被污染。

    形状闸前置拦截后这条保证更强：chain 自带 answer/hit 直接被拒（见
    check_contract_shape），顶层结论连被比较的机会都没有。本函数固定
    「结论不可变」这一不变式，形状闸的具体处置在 check_contract_shape 断言。
    """
    result = {"answer": "原答案", "hit": True, "evidence": [{"value": "6"}], "coverage": 1.0}
    for label, evil in (
        ("answer", {"state": "accepted", "answer": "被篡改的答案"}),
        ("hit", {"state": "accepted", "hit": False}),
        ("both", {"state": "accepted", "answer": "改了", "hit": False}),
    ):
        out = attach_evidence_chain(result, evil)
        _check("红线", out.get("answer") == "原答案" and out.get("hit") is True,
               "chain 携带 %s 时顶层 answer/hit 必须维持原值" % label)
        _check("红线", out.get("evidence") == result["evidence"],
               "chain 携带 %s 时不得改动 evidence" % label)


def check_contract_shape():
    """契约形状闸：chain 自带 answer/hit 视为越权，整条丢弃并写 advisory_error。"""
    result = {
        "answer": "原答案", "hit": True,
        "evidence": [{"value": "6"}], "coverage": 1.0,
        "advisory": {"candidates": ["备选"]},
    }
    before = dict(result)
    for label, evil, leaked_keys in (
        ("answer", {"state": "accepted", "answer": "被篡改的答案"}, ("answer",)),
        ("hit", {"state": "accepted", "hit": False}, ("hit",)),
        ("both", {"state": "accepted", "answer": "改了", "hit": False}, ("answer", "hit")),
    ):
        out = attach_evidence_chain(result, evil)
        _check("形状闸", "evidence_chain" not in (out.get("advisory") or {}),
               "chain 携带 %s 时 advisory 不得保留 evidence_chain" % label)
        err = str(out.get("advisory_error") or "")
        _check("形状闸", "越权产出" in err and "evidence_chain" in err,
               "chain 携带 %s 时必须写 advisory_error 说明丢弃原因" % label)
        for k in leaked_keys:
            _check("形状闸", k in err,
                   "chain 携带 %s 时 advisory_error 应点名越权字段 %s" % (label, k))
        _check("形状闸", (out.get("advisory") or {}).get("candidates") == ["备选"],
               "形状闸不得破坏既有 advisory 内容")
        _check("形状闸", result == before, "形状闸不得修改入参")

    # 合法 chain 不含 answer/hit → 正常挂载，形状闸不得误杀
    ok = {"state": "accepted", "confidence": "high", "reason": "r"}
    out = attach_evidence_chain(result, ok)
    _check("形状闸", (out.get("advisory") or {}).get("evidence_chain") == ok,
           "合法 chain 应正常挂载，形状闸不得误杀")
    _check("形状闸", not out.get("advisory_error"), "合法 chain 不得写 advisory_error")
    _check("形状闸", (out.get("advisory") or {}).get("candidates") == ["备选"],
           "合法 chain 挂载不得破坏既有 advisory 内容")


def check_mount_readonly():
    """挂载只读：合法 chain 只加 advisory.evidence_chain，既有字段逐字段不变。"""
    result = {
        "answer": "共有 6 种", "hit": True,
        "evidence": [{"value": "6", "source": "rule"}],
        "coverage": 1.0, "mode": "rule",
    }
    before = dict(result)
    chain = {"state": "accepted", "confidence": "high", "reason": "r"}
    out = attach_evidence_chain(result, chain)
    for k, v in before.items():
        _check("只读", k in out and out[k] == v, "挂载不得改动既有字段 %s" % k)
    _check("只读", (out.get("advisory") or {}).get("evidence_chain") == chain,
           "合法 chain 应挂在 advisory.evidence_chain")

    # chain 非 dict / 空 → 原样返回
    for bad in (None, {}, "x", []):
        _check("只读", attach_evidence_chain(result, bad) is result,
               "chain 为 %r 时应原样返回入参对象" % (bad,))


def main():
    check_default_off()
    check_three_states()
    check_skip_boundaries()
    check_input_tolerance()
    check_redline()
    check_contract_shape()
    check_mount_readonly()

    print("=" * 74)
    if FAILS:
        print("自检结果: FAIL（%d 项）" % len(FAILS))
        for section, msg in FAILS:
            print("  - [%s] %s" % (section, msg))
        return 1
    print("自检结果: PASS  默认关闭/三态判定/4 类边界/输入容错/红线闸/契约形状闸/挂载只读 全通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
