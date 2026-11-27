"""预留过期三支测试的公共夹具。

约定：
- 每个用例前把库清空并重新播种，避免与既有用例互相污染；
- 造“过期预留”时直接写入待生效租约并占池一格，模拟预留占位；
- 所有读取都通过服务层/数据库，不绕开被测逻辑。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from app import seed
from app.db import 连接

预留原因 = "预留过期已入匣"


def 重置库() -> None:
    conn = 连接()
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        表名 = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        for name in 表名:
            conn.execute(f'DROP TABLE IF EXISTS "{name}"')
        conn.commit()
    finally:
        conn.close()
    seed.初始化库()
    # 三支只谈预留过期：清掉播种自带的租约/回收噪声，占用归零便于按增量断言。
    conn = 连接()
    try:
        conn.execute("DELETE FROM 心跳")
        conn.execute("DELETE FROM 回收匣")
        conn.execute("DELETE FROM 租约")
        conn.execute("UPDATE 资源池 SET 已占=0")
        conn.commit()
    finally:
        conn.close()


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def 造过期预留(
    池键: str = "pool-storage",
    租约号: str = "ls-reserve-01",
    预留秒数: int = 30,
    过期秒数: int = 120,
) -> dict:
    """写入一条已超过预留时限仍未激活的待生效租约，并让它占住池名额。"""
    now = datetime.now(timezone.utc)
    conn = 连接()
    try:
        conn.execute(
            "UPDATE 资源池 SET 已占=已占+1 WHERE 池键=?", (池键,)
        )
        conn.execute(
            """INSERT INTO 租约(租约号,池键,租户,状态,申领时,生效时,到期时刻,续约次数,更新时)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                租约号,
                池键,
                "fixture-reserve",
                "待生效",
                _iso(now - timedelta(seconds=预留秒数 + 过期秒数)),
                "",
                _iso(now + timedelta(hours=3)),
                0,
                _iso(now),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"池键": 池键, "租约号": 租约号}


def 造未过期预留(池键: str = "pool-storage", 租约号: str = "ls-fresh-01") -> dict:
    """写入一条仍在预留时限内的待生效租约，占住池名额但不应被扫走。"""
    now = datetime.now(timezone.utc)
    conn = 连接()
    try:
        conn.execute("UPDATE 资源池 SET 已占=已占+1 WHERE 池键=?", (池键,))
        conn.execute(
            """INSERT INTO 租约(租约号,池键,租户,状态,申领时,生效时,到期时刻,续约次数,更新时)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                租约号,
                池键,
                "fixture-fresh",
                "待生效",
                _iso(now - timedelta(seconds=5)),
                "",
                _iso(now + timedelta(hours=3)),
                0,
                _iso(now),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"池键": 池键, "租约号": 租约号}


def 设规(键: str, 值) -> None:
    conn = 连接()
    try:
        conn.execute(
            "INSERT INTO 租账规(键,值) VALUES (?,?) ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
            (键, str(值)),
        )
        conn.commit()
    finally:
        conn.close()


def 池已占(池键: str) -> int:
    conn = 连接()
    try:
        return int(conn.execute("SELECT 已占 FROM 资源池 WHERE 池键=?", (池键,)).fetchone()[0])
    finally:
        conn.close()


def 一条(租约号: str) -> dict | None:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 租约 WHERE 租约号=?", (租约号,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def 匣中(租约号: str) -> list[dict]:
    conn = 连接()
    try:
        rows = conn.execute(
            "SELECT * FROM 回收匣 WHERE 租约号=? ORDER BY 入匣时", (租约号,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def 占位租约数() -> int:
    conn = 连接()
    try:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM 租约 WHERE 状态 IN ('生效中','已续约','待生效')"
            ).fetchone()[0]
        )
    finally:
        conn.close()
