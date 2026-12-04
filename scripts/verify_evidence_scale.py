#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据量尺（对外语料）：G1~G5 五门跑在 PUBLIC_DOC_ALLOW 白名单库上。

为什么单立一支：codes/evidence_kb/gates.py 本身能跑，但它要一份现成的库；
CI 上没有库，也没有数据库文件入库（codes/data/evidence/*.db 不跟踪）。
本门现场按白名单建临时库再跑五门，跑完即弃，不写仓库。

钉住的两件事（都是实测踩过的）：
  1) 库必须是白名单 7 篇。用全量语料（49 篇）量出来的 100% 是假的——那些题
     的答案在内部文档里，客户看不到。
  2) 题集用的是 evidence_questions_public.json（20 答 + 5 拒Answer），
     不是旧的 evidence_questions.json（那一份对应含内部文档的旧库）。

用法：python scripts/verify_evidence_scale.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "codes"))

from evidence_kb.gates import main as run_gates        # noqa: E402
from evidence_kb.indexer import PUBLIC_DOC_ALLOW       # noqa: E402


def main():
    corpus = os.path.join(ROOT, "docs")
    questions = os.path.join(ROOT, "codes", "tests", "fixtures",
                             "evidence_questions_public.json")
    tmp = tempfile.mkdtemp(prefix="ev_scale_")
    db = os.path.join(tmp, "public.db")
    # only 必须显式传白名单：main() 的默认是 None = 收全部 .md，
    # 那会把内部 49 篇灌进库里，量出来的 100% 是假绿。
    rc = run_gates(corpus, db, questions, PUBLIC_DOC_ALLOW)
    print("自检结果: %s（库 %s）" % ("PASS" if rc == 0 else "FAIL", tmp))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
