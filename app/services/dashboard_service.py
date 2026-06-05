"""仪表盘聚合服务（M5）

仅做读，不写。所有数据按用户隔离。
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.delivery_log import DeliveryLog
from app.models.shared_news import SharedNewsSnapshot, SharedNewsTitle
from app.models.user_preference import UserPreference
from app.models.user_report import UserReport
from app.schemas.dashboard import (
    DashboardOut,
    DashboardStats,
    HotTitleItem,
    RecentDeliveryItem,
    RecentReportItem,
    TrendBucket,
)

logger = logging.getLogger(__name__)


def _today_bounds_utc() -> tuple[datetime, datetime]:
    """返回当地时区的 [今天 0 点, 明天 0 点) 转成 naive UTC（与 SQLite 列对齐）。"""
    now_local = datetime.now().astimezone()
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1)
    # 转 UTC naive（去 tz 信息），与 SQLite 列存储格式对齐
    return (
        start_local.astimezone(timezone.utc).replace(tzinfo=None),
        end_local.astimezone(timezone.utc).replace(tzinfo=None),
    )


def _strip_tz(dt: datetime) -> datetime:
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


async def _compute_stats(db: AsyncSession, *, user_id: int) -> DashboardStats:
    today_start, today_end = _today_bounds_utc()

    reports_today = (await db.execute(
        select(func.count())
        .select_from(UserReport)
        .where(
            UserReport.user_id == user_id,
            UserReport.generated_at >= today_start,
            UserReport.generated_at < today_end,
        )
    )).scalar_one()

    reports_total = (await db.execute(
        select(func.count())
        .select_from(UserReport)
        .where(UserReport.user_id == user_id)
    )).scalar_one()

    matched_today = (await db.execute(
        select(func.coalesce(func.sum(UserReport.item_count), 0))
        .where(
            UserReport.user_id == user_id,
            UserReport.generated_at >= today_start,
            UserReport.generated_at < today_end,
        )
    )).scalar_one()

    deliveries_today = (await db.execute(
        select(func.count())
        .select_from(DeliveryLog)
        .where(
            DeliveryLog.user_id == user_id,
            DeliveryLog.sent_at >= today_start,
            DeliveryLog.sent_at < today_end,
        )
    )).scalar_one()

    deliveries_succeeded_today = (await db.execute(
        select(func.count())
        .select_from(DeliveryLog)
        .where(
            DeliveryLog.user_id == user_id,
            DeliveryLog.sent_at >= today_start,
            DeliveryLog.sent_at < today_end,
            DeliveryLog.status == "success",
        )
    )).scalar_one()

    success_rate = (
        (deliveries_succeeded_today / deliveries_today) if deliveries_today else 0.0
    )

    pref = (await db.execute(
        select(UserPreference).where(UserPreference.user_id == user_id)
    )).scalars().first()
    monitored_emails = len((pref.delivery_emails or [])) if pref else 0

    return DashboardStats(
        reports_today=int(reports_today or 0),
        reports_total=int(reports_total or 0),
        deliveries_today=int(deliveries_today or 0),
        delivery_success_rate=round(float(success_rate), 4),
        matched_today=int(matched_today or 0),
        monitored_emails=monitored_emails,
    )


async def _recent_reports(db: AsyncSession, *, user_id: int, limit: int = 5) -> List[RecentReportItem]:
    rows = (await db.execute(
        select(UserReport)
        .where(UserReport.user_id == user_id)
        .order_by(UserReport.generated_at.desc())
        .limit(limit)
    )).scalars().all()
    return [RecentReportItem.model_validate(r) for r in rows]


async def _recent_deliveries(db: AsyncSession, *, user_id: int, limit: int = 8) -> List[RecentDeliveryItem]:
    rows = (await db.execute(
        select(DeliveryLog)
        .where(DeliveryLog.user_id == user_id)
        .order_by(DeliveryLog.sent_at.desc())
        .limit(limit)
    )).scalars().all()
    return [RecentDeliveryItem.model_validate(r) for r in rows]


async def _hot_titles(db: AsyncSession, *, hours: int = 24, limit: int = 10) -> List[HotTitleItem]:
    """近 N 小时内 rank 最靠前的标题（去重保留最新一份）。"""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
    rows = (await db.execute(
        select(
            SharedNewsTitle.title,
            SharedNewsTitle.url,
            SharedNewsTitle.rank,
            SharedNewsTitle.fetched_at,
            SharedNewsSnapshot.platform_name,
        )
        .join(SharedNewsSnapshot, SharedNewsSnapshot.id == SharedNewsTitle.snapshot_id)
        .where(SharedNewsTitle.fetched_at >= since)
        .order_by(SharedNewsTitle.rank.asc(), SharedNewsTitle.fetched_at.desc())
        .limit(limit * 4)  # 多取一些，便于按标题去重
    )).all()

    seen: set[str] = set()
    out: List[HotTitleItem] = []
    for title, url, rank, fetched_at, platform_name in rows:
        if title in seen:
            continue
        seen.add(title)
        out.append(HotTitleItem(
            title=title,
            platform_name=platform_name or "",
            rank=int(rank or 0),
            url=url or "",
            fetched_at=fetched_at,
        ))
        if len(out) >= limit:
            break
    return out


async def _trend(db: AsyncSession, *, user_id: int, days: int = 7) -> List[TrendBucket]:
    """近 N 天的报告/推送/命中数趋势。"""
    today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days - 1)
    start_utc_naive = start.astimezone(timezone.utc).replace(tzinfo=None)

    reports = (await db.execute(
        select(UserReport.generated_at, UserReport.item_count)
        .where(
            UserReport.user_id == user_id,
            UserReport.generated_at >= start_utc_naive,
        )
    )).all()
    deliveries = (await db.execute(
        select(DeliveryLog.sent_at)
        .where(
            DeliveryLog.user_id == user_id,
            DeliveryLog.sent_at >= start_utc_naive,
        )
    )).all()

    rep_count: Counter[str] = Counter()
    matched_count: Counter[str] = Counter()
    deliv_count: Counter[str] = Counter()

    for gen, item_count in reports:
        d = gen.astimezone() if gen.tzinfo else gen.replace(tzinfo=timezone.utc).astimezone()
        key = d.strftime("%Y-%m-%d")
        rep_count[key] += 1
        matched_count[key] += int(item_count or 0)
    for (sent,) in deliveries:
        d = sent.astimezone() if sent.tzinfo else sent.replace(tzinfo=timezone.utc).astimezone()
        key = d.strftime("%Y-%m-%d")
        deliv_count[key] += 1

    out: List[TrendBucket] = []
    for i in range(days):
        d = start + timedelta(days=i)
        key = d.strftime("%Y-%m-%d")
        out.append(TrendBucket(
            date=key,
            reports=rep_count.get(key, 0),
            deliveries=deliv_count.get(key, 0),
            matched=matched_count.get(key, 0),
        ))
    return out


async def get_dashboard(db: AsyncSession, *, user_id: int) -> DashboardOut:
    stats = await _compute_stats(db, user_id=user_id)
    recent_reports = await _recent_reports(db, user_id=user_id)
    recent_deliveries = await _recent_deliveries(db, user_id=user_id)
    hot_titles = await _hot_titles(db)
    trend = await _trend(db, user_id=user_id)
    return DashboardOut(
        stats=stats,
        recent_reports=recent_reports,
        recent_deliveries=recent_deliveries,
        hot_titles=hot_titles,
        trend=trend,
        server_time=datetime.now(timezone.utc),
    )