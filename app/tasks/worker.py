"""ARQ Worker 入口

M2 起：
- heartbeat：每 15 分钟一次心跳，验证 worker 与 Redis 连通
- shared_news_crawl：按 settings.SHARED_NEWS_CRAWL_CRON 调度共享爬取
- shared_rss_crawl：按 settings.SHARED_RSS_CRAWL_CRON 调度（M2 当前为占位 NOOP，M3 接入）
- 同时把 shared_news_crawl 暴露为可被前端通过 enqueue 触发的函数（手动爬取）
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional, Set

from arq.connections import RedisSettings
from arq import cron

from app.core.config import settings


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("trendradar.worker")


# ----------------------- 任务实现 -----------------------

async def heartbeat(ctx: dict) -> dict:
    """心跳任务，验证 worker 在线。"""
    now = datetime.now(timezone.utc).isoformat()
    logger.info("💓 heartbeat at %s", now)
    return {"alive": True, "time": now}


async def shared_news_crawl(ctx: dict) -> dict:
    """共享热榜爬取任务（全局，所有用户共用）。

    在 ARQ async worker 中执行；底层抓取被 crawl_service 封装为
    asyncio.to_thread 调用，避免阻塞事件循环。
    """
    from app.db.session import get_session_factory
    from app.services.crawl_service import crawl_shared_news

    session_factory = get_session_factory()
    async with session_factory() as db:
        summary = await crawl_shared_news(db)
    logger.info(
        "shared_news_crawl done: requested=%s succeeded=%s failed=%s titles=%s",
        summary.requested, summary.succeeded, summary.failed, summary.total_titles,
    )
    return {
        "requested": summary.requested,
        "succeeded": summary.succeeded,
        "failed": summary.failed,
        "failed_ids": summary.failed_ids,
        "total_titles": summary.total_titles,
        "snapshot_ids": summary.snapshot_ids,
        "started_at": summary.started_at.isoformat(),
        "finished_at": summary.finished_at.isoformat(),
    }


async def shared_rss_crawl(ctx: dict) -> dict:
    """共享 RSS 抓取任务（M7+：feedparser 真实抓取）。"""
    from app.db.session import get_session_factory
    from app.services.rss_service import crawl_shared_rss

    session_factory = get_session_factory()
    async with session_factory() as db:
        summary = await crawl_shared_rss(db)
    logger.info(
        "shared_rss_crawl done: feeds=%s ok=%s fail=%s new_items=%s skipped=%s",
        summary.feeds_total, summary.feeds_succeeded, summary.feeds_failed,
        summary.new_items, summary.skipped_items,
    )
    return {
        "feeds_total": summary.feeds_total,
        "feeds_succeeded": summary.feeds_succeeded,
        "feeds_failed": summary.feeds_failed,
        "failed_urls": summary.failed_urls,
        "new_items": summary.new_items,
        "skipped_items": summary.skipped_items,
        "started_at": summary.started_at.isoformat(),
        "finished_at": summary.finished_at.isoformat(),
    }


async def user_pipeline(ctx: dict, user_id: int, mode: Optional[str] = None,
                        lookback_hours: int = 24,
                        deliver: bool = True) -> dict:
    """单用户流水线（M4）：filter → build report → deliver。

    - deliver=True 时按用户偏好执行邮件推送（无收件人则记 skipped 日志）
    - 推送失败不会让流水线整体失败（邮件错误隔离在 delivery_service 内）
    """
    from app.db.session import get_session_factory
    from app.services.filter_service import run_filter_for_user, run_rss_filter_for_user
    from app.services.report_service import build_user_report, get_effective_report_mode
    from app.services.delivery_service import deliver_report

    session_factory = get_session_factory()
    async with session_factory() as db:
        effective_mode = mode or await get_effective_report_mode(db, user_id)
        summary = await run_filter_for_user(
            db, user_id=user_id, lookback_hours=lookback_hours,
        )
        rss_summary = await run_rss_filter_for_user(
            db, user_id=user_id, lookback_hours=lookback_hours,
        )
        report = await build_user_report(
            db, user_id=user_id, summary=summary, mode=effective_mode,
            rss_summary=rss_summary,
        )
        delivery: Optional[dict] = None
        if deliver:
            d = await deliver_report(db, report=report)
            delivery = {
                "attempted": d.attempted,
                "succeeded": d.succeeded,
                "failed": d.failed,
                "skipped": d.skipped,
                "log_ids": d.log_ids,
                "detail": d.detail,
            }
    logger.info(
        "user_pipeline user_id=%s mode=%s report_id=%s items=%d delivery=%s",
        user_id, effective_mode, report.id, report.item_count, delivery,
    )
    return {
        "user_id": user_id,
        "mode": effective_mode,
        "report_id": report.id,
        "item_count": report.item_count,
        "delivery": delivery,
    }


async def fan_out_user_pipelines(ctx: dict) -> dict:
    """全量用户流水线 fan-out。

    供 cron 调用：扫所有 active user，逐个 enqueue user_pipeline。
    每个用户的具体 cron 由 user_preferences.delivery_cron 控制 —— M3 简化为
    所有用户都跟随这个 fan-out 节奏；M4 起再做按用户独立时间窗的过滤。
    """
    from app.db.session import get_session_factory
    from app.models.user import User
    from sqlalchemy import select

    enqueued: list[int] = []
    skipped: list[int] = []
    session_factory = get_session_factory()
    async with session_factory() as db:
        rows = (await db.execute(
            select(User.id).where(User.is_active.is_(True))
        )).all()
        active_ids = [int(r[0]) for r in rows]

    pool = ctx.get("redis")
    if pool is None:
        logger.warning("fan_out_user_pipelines: ctx 缺 redis pool，跳过 enqueue")
        return {"enqueued": [], "skipped": active_ids, "reason": "no_redis"}

    for uid in active_ids:
        job = await pool.enqueue_job("user_pipeline", uid)
        if job is None:
            skipped.append(uid)
        else:
            enqueued.append(uid)
    logger.info(
        "fan_out_user_pipelines: total=%d enqueued=%d skipped=%d",
        len(active_ids), len(enqueued), len(skipped),
    )
    return {"enqueued": enqueued, "skipped": skipped}


# ----------------------- cron 表达式解析 -----------------------

def _parse_cron_field(field: str, lo: int, hi: int) -> Optional[Set[int]]:
    """简单 cron 字段解析器，支持: '*'、'a'、'a-b'、'*/n'、'a-b/n'、逗号列表。

    返回 None 表示 '*'（所有值，arq 用 None 表示通配）。
    """
    field = (field or "").strip()
    if not field or field == "*":
        return None

    result: Set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            base, step_s = part.split("/", 1)
            step = int(step_s)
        else:
            base = part
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a, b = base.split("-", 1)
            start, end = int(a), int(b)
        else:
            v = int(base)
            start = end = v
        for i in range(start, end + 1, step):
            if lo <= i <= hi:
                result.add(i)
    return result or None


def _cron_from_expr(expr: str, func):
    """根据 5 段 cron 表达式构造 arq.cron(...)。"""
    parts = (expr or "").split()
    if len(parts) != 5:
        raise ValueError(f"非法 cron 表达式: {expr!r}")
    minute, hour, day, month, weekday = parts
    return cron(
        func,
        minute=_parse_cron_field(minute, 0, 59),
        hour=_parse_cron_field(hour, 0, 23),
        day=_parse_cron_field(day, 1, 31),
        month=_parse_cron_field(month, 1, 12),
        weekday=_parse_cron_field(weekday, 0, 6),
    )


# ----------------------- ARQ 配置 -----------------------

async def startup(ctx: dict) -> None:
    logger.info("🚀 ARQ worker started; news_cron=%s rss_cron=%s",
                settings.SHARED_NEWS_CRAWL_CRON, settings.SHARED_RSS_CRAWL_CRON)


async def shutdown(ctx: dict) -> None:
    logger.info("👋 ARQ worker stopped")


def _redis_settings() -> RedisSettings:
    """解析 REDIS_URL → RedisSettings。"""
    from urllib.parse import urlparse

    parsed = urlparse(settings.REDIS_URL)
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=int((parsed.path or "/0").lstrip("/") or 0),
        password=parsed.password,
    )


class WorkerSettings:
    """ARQ Worker 配置"""

    redis_settings = _redis_settings()
    # 暴露给 enqueue_job 调度的函数列表
    functions: list[Any] = [heartbeat, shared_news_crawl, shared_rss_crawl,
                            user_pipeline, fan_out_user_pipelines]
    cron_jobs: list[Any] = [
        cron(heartbeat, minute={0, 15, 30, 45}),
        _cron_from_expr(settings.SHARED_NEWS_CRAWL_CRON, shared_news_crawl),
        _cron_from_expr(settings.SHARED_RSS_CRAWL_CRON, shared_rss_crawl),
        # M3：每小时整点对所有活跃用户做一次 fan-out
        cron(fan_out_user_pipelines, minute={0}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 10