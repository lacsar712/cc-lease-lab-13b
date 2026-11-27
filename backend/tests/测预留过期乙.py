"""失败测乙：互证把漏扫影子误标成已释放 → 必须识别并报差异。

场景：预留已过期但仍未被扫描，池占用与未回收租约数恰好相等。
现状互证只看计数、把待生效当占用，于是报「对齐」——等于把漏扫影子误标成已释放。
要求：互证必须识别「过期未入匣」的影子并判为不对齐；且互证只读，不得擅自释放或入匣。

见红方式：
    cd backend && .venv/bin/python -m pytest tests/测预留过期乙.py -q
"""
from __future__ import annotations

import pytest

from tests.预留夹具 import (
    一条,
    匣中,
    占位租约数,
    池已占,
    造过期预留,
    预留原因,
    设规,
    重置库,
)
from app.services import 互证


@pytest.fixture(autouse=True)
def _净库():
    重置库()
    yield


def test_互证识别过期未入匣的影子():
    设规("预留秒数", 30)
    h = 造过期预留(池键="pool-storage", 租约号="ls-shadow-01", 预留秒数=30, 过期秒数=120)

    # 现状：计数自洽（池已占 == 占位租约数），互证容易误判为对齐
    assert 池已占(h["池键"]) == 占位租约数()

    rep = 互证.跑一次()

    assert rep["是否全部对齐"] is False, "过期未入匣的预留是影子，不得判为对齐"
    摘要 = str(rep.get("差异摘要", ""))
    assert ("预留" in 摘要) or (h["租约号"] in 摘要), "差异摘要应点出过期预留影子"
    assert not [x for x in 匣中(h["租约号"]) if x["原因"] == 预留原因], "互证只读，不得擅自入匣"


def test_影子扫走之后互证复绿():
    设规("预留秒数", 30)
    h = 造过期预留(池键="pool-storage", 租约号="ls-shadow-02", 预留秒数=30, 过期秒数=120)

    from app.services import 回收

    回收.扫描并入匣()
    rep = 互证.跑一次()

    assert 一条(h["租约号"])["状态"] == "已回收"
    assert rep["是否全部对齐"] is True, "影子入匣释占后互证应对齐"
