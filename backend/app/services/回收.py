from __future__ import annotations

import uuid

from app.db import 连接
from app.services import 租约, 校验, 说明


def _留痕(conn, 操作, 租约号="", 详情=""):
    conn.execute(
        "INSERT INTO 操作留痕(时刻,操作,租约号,详情) VALUES (?,?,?,?)",
        (校验.此刻(), 操作, 租约号, 详情),
    )


def 入匣(body: dict) -> dict:
    租约号 = 校验.租约号(body.get("租约号"))
    原因 = str(body.get("原因") or "到期未续")
    row = 说明.租约一条(租约号)
    if not row:
        raise ValueError("无此租约")
    回收号 = str(body.get("回收号") or f"rc-{uuid.uuid4().hex[:8]}")
    conn = 连接()
    try:
        已有 = conn.execute(
            "SELECT 回收号 FROM 回收匣 WHERE 租约号=? AND 状态 IN ('待回收','已回收')",
            (租约号,),
        ).fetchone()
        if 已有:
            return dict(
                conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (已有["回收号"],)).fetchone()
            )
        try:
            conn.execute(
                """INSERT OR IGNORE INTO 回收匣(回收号,租约号,池键,租户,原因,状态,入匣时,处置时)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    回收号,
                    租约号,
                    row["池键"],
                    row["租户"],
                    原因,
                    "待回收",
                    校验.此刻(),
                    "",
                ),
            )
        except Exception:
            conn.rollback()
            raise
        _留痕(conn, "租约入回收匣", 租约号, 原因)
        conn.commit()
        return dict(conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone())
    finally:
        conn.close()


def 确认回收(回收号: str) -> dict:
    """确认入匣条目：匣状态、租约已回收、池释占同事务双写，杜绝半途残影与自锁。"""
    from app.db import 事务

    with 事务() as conn:
        row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        if not row:
            raise ValueError("无此回收记录")
        if row["状态"] != "待回收":
            raise ValueError("仅待回收可确认")
        conn.execute(
            "UPDATE 回收匣 SET 状态='已回收', 处置时=? WHERE 回收号=?",
            (校验.此刻(), 回收号),
        )
        租约.标记回收(row["租约号"], conn=conn)
        _留痕(conn, "确认回收", row["租约号"], 回收号)
        return dict(conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone())


def 作废(回收号: str, 原因: str = "误回收") -> dict:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        if not row:
            raise ValueError("无此回收记录")
        if row["状态"] != "待回收":
            raise ValueError("仅待回收可作废")
        conn.execute(
            "UPDATE 回收匣 SET 状态='已作废', 处置时=?, 原因=? WHERE 回收号=?",
            (校验.此刻(), 原因, 回收号),
        )
        _留痕(conn, "回收作废", row["租约号"], 原因)
        conn.commit()
        return dict(conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone())
    finally:
        conn.close()


def 扫描并入匣() -> list:
    """扫描两类逾期：生效/已续约逾期 → 入匣标记回收；待生效超预留 → 入匣并释占。

    两路扫描可能同时触发。全部处置在同一个 BEGIN IMMEDIATE 事务内完成，
    过期预留走 INSERT OR IGNORE 抢占，重复/并发的第二路拿不到写入即跳过，
    所以不会双入匣，也不会双减占。
    """
    from app.db import 事务
    from app.services import 预留

    with 事务() as conn:
        逾期 = _收逾期生效(conn)
        过期预留 = 预留.扫描并入匣(conn)
        conn.execute(
            "INSERT INTO 操作留痕(时刻,操作,详情) VALUES (?,?,?)",
            (校验.此刻(), "扫描逾期并入匣", f"逾期生效 {len(逾期)} 条 / 过期预留 {len(过期预留)} 条"),
        )
        return 逾期 + 过期预留


def _收逾期生效(conn) -> list:
    """生效中/已续约且过宽限的租约：入匣并标记已回收（同一事务内）。"""
    try:
        宽限 = int(说明.租账规().get("心跳宽限分钟", "15"))
    except ValueError:
        宽限 = 15
    out = []
    rows = conn.execute("SELECT * FROM 租约 WHERE 状态 IN ('生效中','已续约')").fetchall()
    for row in rows:
        if not 校验.是否到期(row["到期时刻"], 宽限):
            continue
        租约号 = row["租约号"]
        池键 = row["池键"]
        此刻 = 校验.此刻()
        cur = conn.execute(
            """INSERT OR IGNORE INTO 回收匣(回收号,租约号,池键,租户,原因,状态,入匣时,处置时)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                f"rc-{租约号}-逾期",
                租约号,
                池键,
                row["租户"],
                "到期未续",
                "已回收",
                此刻,
                此刻,
            ),
        )
        if cur.rowcount == 0:
            continue
        改 = conn.execute(
            "UPDATE 租约 SET 状态='已回收', 更新时=? WHERE 租约号=? AND 状态 IN ('生效中','已续约')",
            (此刻, 租约号),
        )
        if 改.rowcount == 0:
            continue
        conn.execute(
            "UPDATE 资源池 SET 已占=MAX(0,已占-1), 更新时=? WHERE 池键=?",
            (此刻, 池键),
        )
        conn.execute(
            "INSERT INTO 操作留痕(时刻,操作,租约号,池键,详情) VALUES (?,?,?,?,?)",
            (此刻, "逾期入回收匣", 租约号, 池键, "到期未续"),
        )
        out.append({"回收号": f"rc-{租约号}-逾期", "租约号": 租约号, "池键": 池键, "原因": "到期未续"})
    return out