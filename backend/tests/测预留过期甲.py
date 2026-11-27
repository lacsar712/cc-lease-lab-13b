"""失败测甲：预留已过期仍占着池名额 → 扫描后必须入匣并释放占用。

这支先见红：现状扫描只处理「生效中/已续约」，过期预留永远占名额。
见红方式：
    cd backend && .venv/bin/python -m pytest tests/测预留过期甲.py -q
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
from app.services import 回收


@pytest.fixture(autouse=True)
def _净库():
    重置库()
    yield


def test_过期预留扫描后入匣并释占():
    设规("预留秒数", 30)
    h = 造过期预留(池键="pool-storage", 租约号="ls-reserve-01", 预留秒数=30, 过期秒数=120)
    占前 = 池已占(h["池键"])

    # 过期预留仍占着池名额：这是要消掉的现状
    assert 一条(h["租约号"])["状态"] == "待生效"

    处理 = 回收.扫描并入匣()

    入匣条目 = [x for x in 匣中(h["租约号"]) if x["原因"] == 预留原因]
    assert 入匣条目, "过期预留必须写入回收匣（原因=预留过期已入匣）"
    assert 入匣条目[0]["状态"] in ("待回收", "已回收")
    assert 一条(h["租约号"])["状态"] == "已回收", "过期预留必须标记已回收"
    assert 池已占(h["池键"]) == 占前 - 1, "过期预留必须释放预留占用"
    assert 处理, "扫描应回报处理条目"


def test_未过期预留不被扫走():
    设规("预留秒数", 600)
    h = 造过期预留(池键="pool-storage", 租约号="ls-reserve-fresh", 预留秒数=600, 过期秒数=-300)
    占前 = 池已占(h["池键"])

    回收.扫描并入匣()

    assert not [x for x in 匣中(h["租约号"]) if x["原因"] == 预留原因], "未到预留时限不得入匣"
    assert 一条(h["租约号"])["状态"] == "待生效", "未过期预留应保持待生效"
    assert 池已占(h["池键"]) == 占前, "未过期预留不得释放占用"
