# -*- coding: utf-8 -*-
"""输入卫生回归：客户端可控的 context、以及 judge_cache 连接不新建空库。

两处都是"外部输入把内部状态弄脏"的同一类缺陷：
  1) req.context.entities 里放 dict → 旧实现 str() 出 "{'mention': 'P005'}的库存呢"，
     脏题面直接进检索与评测；
  2) sqlite3.connect 对不存在的库路径会新建空库 → 判定档缓存把"库不存在"变成
     "目录里多了个 8KB 空库 + judge_cache 表"。
"""
import os
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
CODES = os.path.dirname(HERE)
if CODES not in sys.path:
    sys.path.insert(0, CODES)

import query_understand as qu


def test_resolve_takes_mention_from_dict_entity():
    r = qu.understand("它的库存呢", {}, ctx={"entities": [{"mention": "P005"}]})
    assert r["resolved"] == "P005的库存呢", r["resolved"]


def test_resolve_ignores_non_string_and_unknown_dict():
    assert qu.understand("它的库存呢", {}, ctx={"entities": [123]})["resolved"] == "它的库存呢"
    assert qu.understand("它的库存呢", {}, ctx={"entities": [{"foo": "P005"}]})["resolved"] == "它的库存呢"


def test_resolve_keeps_plain_string_entity():
    assert qu.understand("它的库存呢", {}, ctx={"entities": ["P005"]})["resolved"] == "P005的库存呢"
    assert qu.understand("它的库存呢", {}, ctx={"entity": " P007 "})["resolved"] == "P007的库存呢"


def test_open_judge_cache_never_creates_missing_db(tmp_path):
    import api_server

    ghost = str(tmp_path / "ghost.db")
    assert api_server._open_judge_cache(ghost) is None
    assert not os.path.exists(ghost), "库不存在时不许建空文件"


def test_open_judge_cache_opens_existing_db(tmp_path):
    import api_server

    real = str(tmp_path / "real.db")
    sqlite3.connect(real).close()
    db = api_server._open_judge_cache(real)
    try:
        assert db is not None
        assert db.execute("SELECT 1").fetchone()[0] == 1
    finally:
        db.close()


def test_open_judge_cache_without_path():
    import api_server

    assert api_server._open_judge_cache("") is None
    assert api_server._open_judge_cache(None) is None
