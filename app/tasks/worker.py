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
    集成自适应调度：根据调度引擎决策决定爬取哪些平台。
    """
    from app.db.session import get_session_factory
    from app.services.crawl_service import crawl_shared_news, _load_platform_specs_from_yaml
    from app.services.scheduler_service import AdaptiveScheduler

    # 自适应调度：获取需要爬取的平台列表
    redis_pool = ctx.get("redis")
    scheduler = AdaptiveScheduler(redis_pool=redis_pool)
    platforms = _load_platform_specs_from_yaml()
    platform_dicts = [{"id": p.id, "name": p.name, "enabled": True} for p in platforms]

    decision = await scheduler.decide(platform_dicts, [])

    # 只爬取调度引擎判定需要爬取的源
    active_platforms = [p for p in platforms if p.id in decision.active_sources]
    low_freq_platforms = [p for p in platforms if p.id in decision.low_freq_sources]
    crawl_platforms = active_platforms + low_freq_platforms

    if not crawl_platforms:
        logger.info("shared_news_crawl: 调度引擎判定无需爬取，跳过")
        return {"requested": 0, "succeeded": 0, "failed": 0, "total_titles": 0}

    logger.info(
        "shared_news_crawl: 调度决策 active=%d low_freq=%d skipped=%d",
        len(active_platforms), len(low_freq_platforms), len(decision.skipped_sources),
    )

    session_factory = get_session_factory()
    async with session_factory() as db:
        summary = await crawl_shared_news(db, platforms=crawl_platforms)

    # 反馈爬取结果给调度引擎
    for p in crawl_platforms:
        # 简化：用总标题数作为新增数（精确值需要 crawl_service 返回每平台数据）
        await scheduler.record_crawl_result(
            source_id=p.id, source_type="platform",
            new_count=summary.total_titles // max(len(crawl_platforms), 1),
        )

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
    """共享 RSS 抓取任务（M7+：feedparser 真实抓取）。

    集成自适应调度：根据调度引擎决策决定爬取哪些 RSS 源。
    """
    from app.db.session import get_session_factory
    from app.services.rss_service import crawl_shared_rss, _load_feed_specs_from_yaml
    from app.services.scheduler_service import AdaptiveScheduler

    # 自适应调度：获取需要爬取的 RSS 源列表
    redis_pool = ctx.get("redis")
    scheduler = AdaptiveScheduler(redis_pool=redis_pool)
    feed_specs = _load_feed_specs_from_yaml()
    feed_dicts = [
        {"id": f.get("name", ""), "name": f.get("name", ""), "enabled": f.get("enabled", True),
         "max_age_days": f.get("max_age_days")}
        for f in feed_specs
    ]

    decision = await scheduler.decide([], feed_dicts)

    # 记录调度决策
    logger.info(
        "shared_rss_crawl: 调度决策 active=%d low_freq=%d skipped=%d",
        len(decision.active_sources), len(decision.low_freq_sources),
        len(decision.skipped_sources),
    )

    session_factory = get_session_factory()
    async with session_factory() as db:
        summary = await crawl_shared_rss(db)

    # 反馈爬取结果给调度引擎
    for spec in feed_specs:
        if spec.get("enabled", True):
            await scheduler.record_crawl_result(
                source_id=spec.get("name", ""), source_type="rss",
                new_count=summary.new_items // max(len(feed_specs), 1),
            )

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


async def smart_crawl(ctx: dict) -> dict:
    """统一智能爬取任务：一次调度决策同时处理热榜和 RSS。

    替代分开的 shared_news_crawl + shared_rss_crawl：
    1. 自适应调度引擎统一决策哪些源需要爬取
    2. 热榜和 RSS 分别执行爬取
    3. 爬取后对数据做跨源去重（可选）
    4. 按源反馈结果给调度引擎，驱动自适应升降级
    """
    from app.db.session import get_session_factory
    from app.services.crawl_service import crawl_shared_news, _load_platform_specs_from_yaml
    from app.services.rss_service import crawl_shared_rss, _load_feed_specs_from_yaml
    from app.services.scheduler_service import AdaptiveScheduler
    from app.core.config import settings as app_settings

    redis_pool = ctx.get("redis")
    scheduler = AdaptiveScheduler(redis_pool=redis_pool)

    # 加载源配置
    platforms = _load_platform_specs_from_yaml()
    feed_specs = _load_feed_specs_from_yaml()

    platform_dicts = [{"id": p.id, "name": p.name, "enabled": True} for p in platforms]
    feed_dicts = [
        {"id": f.get("name", ""), "name": f.get("name", ""), "enabled": f.get("enabled", True),
         "max_age_days": f.get("max_age_days")}
        for f in feed_specs
    ]

    # 一次调度决策：同时决定热榜和 RSS 哪些源需要爬取
    decision = await scheduler.decide(platform_dicts, feed_dicts)

    crawl_platform_ids = set(decision.active_sources + decision.low_freq_sources)
    crawl_feed_names = set(decision.active_sources + decision.low_freq_sources)

    # 过滤出需要爬取的平台和 RSS 源
    crawl_platforms = [p for p in platforms if p.id in crawl_platform_ids]
    # RSS 源的 source_id 就是 feed name
    crawl_feeds = [f.get("name", "") for f in feed_specs
                   if f.get("enabled", True) and f.get("name", "") in crawl_feed_names]

    logger.info(
        "smart_crawl: 调度决策 platforms=%d feeds=%d skipped=%d promoted=%d demoted=%d",
        len(crawl_platforms), len(crawl_feeds), len(decision.skipped_sources),
        len(decision.promoted), len(decision.demoted),
    )

    news_summary = None
    rss_summary = None

    session_factory = get_session_factory()
    async with session_factory() as db:
        # 热榜爬取
        if crawl_platforms:
            news_summary = await crawl_shared_news(db, platforms=crawl_platforms)

        # RSS 爬取
        if crawl_feeds:
            rss_summary = await crawl_shared_rss(db, feed_names=crawl_feeds)

    # 反馈爬取结果给调度引擎
    if news_summary:
        # 简化：用总标题数均摊到各平台（精确值需要 crawl_service 返回每平台数据）
        per_platform = news_summary.total_titles // max(len(crawl_platforms), 1)
        for p in crawl_platforms:
            await scheduler.record_crawl_result(
                source_id=p.id, source_type="platform",
                new_count=per_platform,
            )

    if rss_summary and rss_summary.per_feed_new_items:
        for feed_name, count in rss_summary.per_feed_new_items.items():
            await scheduler.record_crawl_result(
                source_id=feed_name, source_type="rss",
                new_count=count,
            )

    # 跨源去重（可选，在入库后对最近数据做去重标记）
    dedup_info = {"enabled": False}
    if app_settings.SCHEDULER_CROSS_SOURCE_DEDUP_ENABLED:
        dedup_info = await _run_cross_source_dedup(db_session_factory=session_factory)

    result = {
        "news": {
            "requested": news_summary.requested if news_summary else 0,
            "succeeded": news_summary.succeeded if news_summary else 0,
            "failed": news_summary.failed if news_summary else 0,
            "total_titles": news_summary.total_titles if news_summary else 0,
        } if news_summary else None,
        "rss": {
            "feeds_total": rss_summary.feeds_total if rss_summary else 0,
            "feeds_succeeded": rss_summary.feeds_succeeded if rss_summary else 0,
            "feeds_failed": rss_summary.feeds_failed if rss_summary else 0,
            "new_items": rss_summary.new_items if rss_summary else 0,
        } if rss_summary else None,
        "dedup": dedup_info,
        "promoted": decision.promoted,
        "demoted": decision.demoted,
    }
    logger.info("smart_crawl done: %s", result)
    return result


async def _run_cross_source_dedup(db_session_factory) -> dict:
    """对最近爬取的数据执行跨源去重，返回去重统计。"""
    try:
        from app.services.normalizer_service import normalize_platform_item, normalize_rss_item
        from app.services.cross_source_dedup_service import dedup_cross_source
        from app.models.shared_news import SharedNewsTitle, SharedNewsSnapshot
        from app.models.shared_rss import SharedRSSItem, SharedRSSFeed
        from app.core.config import settings as _settings
        from sqlalchemy import select

        async with db_session_factory() as db:
            # 获取最近 1 小时的热榜标题
            from datetime import timedelta
            cutoff = datetime.now(timezone.utc) - timedelta(hours=1)

            news_rows = (await db.execute(
                select(SharedNewsTitle, SharedNewsSnapshot.platform_name)
                .join(SharedNewsSnapshot, SharedNewsTitle.snapshot_id == SharedNewsSnapshot.id)
                .where(SharedNewsTitle.fetched_at >= cutoff)
            )).all()

            rss_rows = (await db.execute(
                select(SharedRSSItem, SharedRSSFeed.name)
                .join(SharedRSSFeed, SharedRSSItem.feed_id == SharedRSSFeed.id)
                .where(SharedRSSItem.published_at >= cutoff)
            )).all()

        # 标准化
        items = []
        for title_row, platform_name in news_rows:
            items.append(normalize_platform_item(
                platform_id=title_row.platform_id,
                platform_name=platform_name,
                title=title_row.title,
                url=title_row.url or "",
                rank=title_row.rank or 0,
                fetched_at=title_row.fetched_at,
                extra=title_row.extra,
            ))
        for item_row, feed_name in rss_rows:
            items.append(normalize_rss_item(
                feed_id=feed_name,
                feed_name=feed_name,
                title=item_row.title,
                url=item_row.link or "",
                guid=item_row.guid or "",
                published_at=item_row.published_at,
                author=None,
                summary=item_row.summary,
                fetched_at=item_row.published_at or datetime.now(timezone.utc),
            ))

        if not items:
            return {"enabled": True, "total_input": 0, "duplicates_removed": 0}

        final_items, dedup_result = dedup_cross_source(
            items,
            similarity_threshold=_settings.SCHEDULER_CROSS_SOURCE_SIMILARITY_THRESHOLD,
        )
        return {
            "enabled": True,
            "total_input": dedup_result.total_input,
            "total_output": dedup_result.total_output,
            "duplicates_removed": dedup_result.duplicates_removed,
            "url_dedup": dedup_result.url_dedup_count,
            "title_dedup": dedup_result.title_dedup_count,
            "similar_dedup": dedup_result.similar_dedup_count,
        }
    except Exception as exc:
        logger.warning("跨源去重执行失败: %s", exc)
        return {"enabled": True, "error": str(exc)}


async def user_pipeline(ctx: dict, user_id: int, mode: Optional[str] = None,
                        lookback_hours: int = 24,
                        deliver: bool = True) -> dict:
    """单用户流水线（M4）：filter → dedup → translate → build report → deliver。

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

        # AI 跨数据源去重（同步 AI 调用，用 to_thread 避免阻塞事件循环）
        from app.services.dedup_service import run_dedup
        import asyncio
        summary, rss_summary, dedup_removed = await asyncio.to_thread(
            run_dedup, summary, rss_summary,
        )

        # AI 翻译（同步 AI 调用，用 to_thread 避免阻塞事件循环）
        from app.services.translation_service import run_translation
        summary, rss_summary = await asyncio.to_thread(
            run_translation, summary, rss_summary,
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
    logger.info("🚀 ARQ worker started; smart_crawl_cron=%s",
                settings.SHARED_NEWS_CRAWL_CRON)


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
                            smart_crawl, user_pipeline, fan_out_user_pipelines]
    cron_jobs: list[Any] = [
        cron(heartbeat, minute={0, 15, 30, 45}),
        # 统一智能爬取：替代分开的 shared_news_crawl + shared_rss_crawl
        # cron 触发时机不变（每 15 分钟），调度引擎在任务内部决策哪些源需要爬取
        _cron_from_expr(settings.SHARED_NEWS_CRAWL_CRON, smart_crawl),
        # M3：每小时整点对所有活跃用户做一次 fan-out
        cron(fan_out_user_pipelines, minute={0}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 10