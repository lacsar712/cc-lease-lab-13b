"""预留服务：待生效租约的预留时限与过期入匣。

预留 = 申领后尚未激活的「待生效」租约，它已经占住池名额。
若超过租账规「预留秒数」仍未激活，必须自动扫入回收匣并在同一事务内释放预留占用，
不得让空转的预留永远占着池名额。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services import 校验

过期原因 = "预留过期已入匣"
默认预留秒数 = 300


def 预留秒数() -> int:
    from app.services import 说明

    try:
        return max(1, int(说明.租账规().get("预留秒数", str(默认预留秒数))))
    except (TypeError, ValueError):
        return 默认预留秒数


def 是否过期预留(申领时: str, 预留: int) -> bool:
    """申领时刻 + 预留秒数 已早于当下 → 预留过期。"""
    try:
        dt = 校验.解析时刻(申领时)
    except (TypeError, ValueError):
        return False
    return datetime.now(timezone.utc) > dt + timedelta(seconds=预留)


def 过期预留列表(conn) -> list:
    """只读：列出已过预留时限但仍待生效的租约。供互证识别漏扫影子。"""
    预留 = 预留秒数()
    rows = conn.execute("SELECT * FROM 租约 WHERE 状态='待生效'").fetchall()
    return [dict(r) for r in rows if 是否过期预留(r["申领时"], 预留)]


def 剩余秒数(申领时: str) -> int:
    预留 = 预留秒数()
    try:
        dt = 校验.解析时刻(申领时)
    except (TypeError, ValueError):
        return 0
    now = datetime.now(timezone.utc)
    截止 = dt + timedelta(seconds=预留)
    return int((截止 - now).total_seconds())


def 列表() -> dict:
    """只读；供租约台/资源池展示预留余量、过期待入匣标记。"""
    from app.db import 连接

    conn = 连接()
    try:
        预留 = 预留秒数()
        rows = conn.execute(
            "SELECT * FROM 租约 WHERE 状态='待生效' ORDER BY 申领时"
        ).fetchall()
        明细 = []
        for r in rows:
            剩余 = 剩余秒数(r["申领时"])
            明细.append(
                {
                    "租约号": r["租约号"],
                    "池键": r["池键"],
                    "租户": r["租户"],
                    "申领时": r["申领时"],
                    "剩余秒数": 剩余,
                    "已过期": 剩余 <= 0,
                }
            )
        return {
            "预留秒数": 预留,
            "条数": len(明细),
            "过期数": sum(1 for x in 明细 if x["已过期"]),
            "明细": 明细,
        }
    finally:
        conn.close()


def 扫描并入匣(conn) -> list:
    """在**调用方事务内**把过期预留入匣、标记已回收、释放占用。

    使用 INSERT OR IGNORE + rowcount 抢占：只有真正插入新匣条目的一路才释放一格，
    重复扫描（含并发第二路）拿不到写入即整体跳过，天然拒回刷、防双入匣双减占。
    """
    预留 = 预留秒数()
    此刻 = 校验.此刻()
    out = []
    rows = conn.execute("SELECT * FROM 租约 WHERE 状态='待生效'").fetchall()
    for row in rows:
        if not 是否过期预留(row["申领时"], 预留):
            continue
        租约号 = row["租约号"]
        池键 = row["池键"]
        cur = conn.execute(
            """INSERT OR IGNORE INTO 回收匣(回收号,租约号,池键,租户,原因,状态,入匣时,处置时)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                f"rc-{租约号}-预留",
                租约号,
                池键,
                row["租户"],
                过期原因,
                "已回收",
                此刻,
                此刻,
            ),
        )
        if cur.rowcount == 0:
            # 已在途/已入过匣：这条路径不再标记、不再释占，避免双写。
            continue
        改 = conn.execute(
            "UPDATE 租约 SET 状态='已回收', 更新时=? WHERE 租约号=? AND 状态='待生效'",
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
            (此刻, "预留过期入回收匣", 租约号, 池键, 过期原因),
        )
        out.append(
            {
                "回收号": f"rc-{租约号}-预留",
                "租约号": 租约号,
                "池键": 池键,
                "原因": 过期原因,
            }
        )
    return out
