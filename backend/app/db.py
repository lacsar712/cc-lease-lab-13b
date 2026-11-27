import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

数据目录 = Path(os.environ.get("数据目录", Path(__file__).resolve().parent.parent / "data"))
夹具目录 = Path(os.environ.get("夹具目录", Path(__file__).resolve().parent.parent.parent / "fixtures"))
库路径 = 数据目录 / "租约台.db"


def 连接() -> sqlite3.Connection:
    数据目录.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(库路径, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # 两路扫描争用同一库时，写事务排队等待而非立刻「database is locked」。
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


@contextmanager
def 事务():
    """写事务：BEGIN IMMEDIATE 先拿写锁，令两路扫描串行而非交错。

    「入匣 + 标记已回收 + 释放占用」必须在同一事务内双写，避免半途崩溃留下
    「已入匣未释占」或「已释占未入匣」的残影；一旦异常整体回滚。
    """
    conn = 连接()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()