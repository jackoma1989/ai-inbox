"""归档消息自动清理：开关读写 + 定时任务（默认北京时间每天 03:00）

规则（已与用户确认）：
- 只删「已归档」的消息：is_read = 1 AND is_starred = 0 AND is_knowledge = 0
  （与小程序四分类口径一致）
- 且必须有归档时间、且归档已满 ARCHIVE_RETENTION_DAYS 天（默认 7 天）
- 物理删除，同一事务内一并删除该消息的分享短码
- 开关关闭时任务照常触发但空跑，绝不删除任何数据
- 知识库（is_knowledge = 1）与收藏（is_starred = 1）一样，永不参与自动清理
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import database as db
from .config import settings
from .logs import get_logger

logger = get_logger("cleanup")

AUTO_DELETE_KEY = "auto_delete_archived"
JOB_ID = "auto_delete_archived"

# 三保险删除条件：已读 + 未标星 + 未入知识库 + 有归档时间 + 归档已满 N 天。
# 知识库与收藏一样永不参与自动清理（is_knowledge = 1 直接排除）。
# 用 datetime() 归一化后再比较，兼容 Agent 推送时可能带来的其它 ISO8601 写法
# （如 Z 结尾或 +08:00 偏移）；格式异常时 datetime() 返回 NULL -> 条件不成立 -> 不删。
_EXPIRED_WHERE = (
    "is_read = 1 AND is_starred = 0 AND is_knowledge = 0 "
    "AND archived_at IS NOT NULL "
    "AND datetime(archived_at) <= datetime(?)"
)
SELECT_EXPIRED_SQL = f"SELECT id FROM messages WHERE {_EXPIRED_WHERE} ORDER BY id"
DELETE_EXPIRED_SQL = f"DELETE FROM messages WHERE {_EXPIRED_WHERE}"

_scheduler: BackgroundScheduler | None = None


def is_enabled(conn) -> bool:
    """读取开关（默认关闭）"""
    raw = db.get_setting(conn, AUTO_DELETE_KEY, "0") or "0"
    return raw.strip().lower() in ("1", "true", "yes", "on")


def set_enabled(conn, enabled: bool) -> None:
    """写入开关"""
    db.set_setting(conn, AUTO_DELETE_KEY, "1" if enabled else "0")


def run_cleanup(now: datetime | None = None) -> dict:
    """执行一次清理。开关关闭时只记一条日志，不删除任何数据。

    返回 {"enabled": bool, "deleted": int, "ids": list[int], "cutoff": str | None}
    """
    now = now or datetime.now(timezone.utc)
    with db.get_conn() as conn:
        enabled = is_enabled(conn)
        if not enabled:
            logger.info(
                "自动清理：执行时间(UTC)=%s 开关=关闭 跳过 删除=0 条",
                now.isoformat(timespec="seconds"),
            )
            return {"enabled": False, "deleted": 0, "ids": [], "cutoff": None}

        cutoff = (now - timedelta(days=settings.ARCHIVE_RETENTION_DAYS)).isoformat(timespec="seconds")
        # 拿到写锁，保证「选中的 id」与「实际删除的行」严格一致
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        ids = [row["id"] for row in conn.execute(SELECT_EXPIRED_SQL, (cutoff,)).fetchall()]
        deleted = 0
        if ids:
            placeholders = ",".join("?" * len(ids))
            conn.execute(
                f"DELETE FROM share_tokens WHERE message_id IN ({placeholders})", ids
            )
            cur = conn.execute(DELETE_EXPIRED_SQL, (cutoff,))
            deleted = cur.rowcount
            if deleted != len(ids):
                logger.warning(
                    "自动清理：选中 %d 条但实际删除 %d 条，请人工核对", len(ids), deleted
                )
        conn.commit()

        logger.info(
            "自动清理：执行时间(UTC)=%s 开关=开启 删除=%d 条 ids=%s 截止(UTC)=%s",
            now.isoformat(timespec="seconds"),
            deleted,
            ids,
            cutoff,
        )
        return {"enabled": True, "deleted": deleted, "ids": ids, "cutoff": cutoff}


def start_scheduler() -> BackgroundScheduler:
    """启动定时任务（幂等），并在日志里打印下次执行时间便于核对"""
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    tz_name = settings.SCHEDULER_TIMEZONE
    tz = ZoneInfo(tz_name)
    scheduler = BackgroundScheduler(timezone=tz)
    scheduler.add_job(
        run_cleanup,
        trigger=CronTrigger(
            hour=settings.SCHEDULER_HOUR, minute=settings.SCHEDULER_MINUTE, timezone=tz
        ),
        id=JOB_ID,
        name="归档消息自动清理",
        replace_existing=True,
        # 容器重启错过执行时刻时，1 小时内仍补跑一次；多次错过只跑一次
        misfire_grace_time=3600,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler

    job = scheduler.get_job(JOB_ID)
    next_run = getattr(job, "next_run_time", None)
    logger.info(
        "定时清理已启动：每天 %02d:%02d (%s)，下次执行时间 %s，当前时间 %s，保留天数 %d",
        settings.SCHEDULER_HOUR,
        settings.SCHEDULER_MINUTE,
        tz_name,
        next_run.isoformat() if next_run else "未知",
        datetime.now(tz).isoformat(timespec="seconds"),
        settings.ARCHIVE_RETENTION_DAYS,
    )
    return scheduler


def stop_scheduler() -> None:
    """停止定时任务（幂等）"""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("定时清理已停止")


def scheduler_status() -> dict:
    """调度器状态（供自测 / 排查使用）"""
    if _scheduler is None:
        return {"running": False, "next_run_time": None, "timezone": settings.SCHEDULER_TIMEZONE}
    job = _scheduler.get_job(JOB_ID)
    next_run = getattr(job, "next_run_time", None)
    return {
        "running": _scheduler.running,
        "next_run_time": next_run.isoformat() if next_run else None,
        "timezone": settings.SCHEDULER_TIMEZONE,
    }
