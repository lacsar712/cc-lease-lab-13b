"""争用失败测丙：两路扫描同时跑 → 不得双入匣、不得双减占。

用真实线程并发调用扫描服务（各自建连），重复多轮以放大争用窗口。
现状：入匣/标记/释占分属三次独立提交、无抢占，两路可各入一匣或双减。
要求：同一过期预留最终恰有一条「预留过期已入匣」且占用只减一格。

见红方式：
    cd backend && .venv/bin/python -m pytest tests/测预留过期丙.py -q
"""
from __future__ import annotations

import threading

import pytest

from tests.预留夹具 import (
    一条,
    匣中,
    池已占,
    造过期预留,
    预留原因,
    设规,
    重置库,
)
from app.services import 回收


@pytest.fixture(autouse=True)
def _净库():
    重置库()
    yield


def _并发扫描(路数: int = 2):
    障 = threading.Barrier(路数)
    结果: list = [None] * 路数

    def 跑(i: int):
        try:
            障.wait(timeout=10)
        except threading.BrokenBarrierError:
            pass
        try:
            结果[i] = 回收.扫描并入匣()
        except Exception as e:  # 争用异常也算失败证据，但不吞掉
            结果[i] = e

    ts = [threading.Thread(target=跑, args=(i,)) for i in range(路数)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=30)
    return 结果


def test_两路扫描不双入匣不双减占():
    设规("预留秒数", 30)
    h = 造过期预留(池键="pool-storage", 租约号="ls-race-01", 预留秒数=30, 过期秒数=300)
    占前 = 池已占(h["池键"])
    assert 占前 == 1

    _并发扫描(2)

    条目 = [x for x in 匣中(h["租约号"]) if x["原因"] == 预留原因]
    assert len(条目) == 1, f"并发扫描应恰入匣一条，实得 {len(条目)}"
    assert 一条(h["租约号"])["状态"] == "已回收"
    assert 池已占(h["池键"]) == 占前 - 1, "双减占：占用应只减少一格"


def test_多轮并发仍恰减一格():
    设规("预留秒数", 30)
    h = 造过期预留(池键="pool-storage", 租约号="ls-race-02", 预留秒数=30, 过期秒数=300)
    占前 = 池已占(h["池键"])

    for _ in range(6):
        _并发扫描(3)

    条目 = [x for x in 匣中(h["租约号"]) if x["原因"] == 预留原因]
    assert len(条目) == 1, f"多轮并发后仍应恰一条，实得 {len(条目)}"
    assert 池已占(h["池键"]) == 占前 - 1, "占用只能减一格"
