"""用户独立筛选服务（M3）

从全局共享快照（shared_news_snapshots/titles）读取最近的标题，
按 frequency_words.txt 配置的词组规则进行匹配，按词组聚合统计。

设计原则：
- 数据源：所有平台最近一次 SharedNewsSnapshot（每平台一条）
- 关键词：所有用户共用 settings.FREQUENCY_WORDS_PATH
- 输出：用于 report_service 的 stats 列表 + 元信息
- AI 去重/翻译：由 dedup_service / translation_service 在 pipeline 中处理

关键词文件加载通过临时设置 os.environ["FREQUENCY_WORDS_PATH"]，
直接复用 trendradar/core/frequency.py 的逻辑（避免再写一遍）。
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.shared_news import SharedNewsSnapshot, SharedNewsTitle
from app.models.shared_rss import SharedRSSFeed, SharedRSSItem

logger = logging.getLogger(__name__)


# --------- 数据结构 ---------

@dataclass
class FilteredTitle:
    """筛选命中的单条标题。"""

    title: str
    url: str
    rank: int
    platform_id: str
    platform_name: str
    fetched_at: datetime


@dataclass
class GroupStat:
    """按词组聚合后的统计。"""

    group_key: str
    display_name: str
    count: int
    titles: List[FilteredTitle] = field(default_factory=list)


@dataclass
class FilterRunSummary:
    """一次筛选执行的汇总。"""

    user_id: int
    started_at:datetime
    finished_at: datetime
    total_titles_scanned: int
    matched_count: int
    groups: List[GroupStat]
    platforms: List[str]
    keyword_file: str


# --------- RSS 筛选数据结构 ---------


@dataclass
class RssFilteredItem:
    """筛选命中的单条 RSS 文章。"""

    title: str
    url: str
    feed_name: str
    published_at: Optional[datetime] = None
    summary: Optional[str] = None


@dataclass
class RssGroupStat:
    """按词组聚合后的 RSS 统计。"""

    group_key: str
    display_name: str
    count: int
    items: List[RssFilteredItem] = field(default_factory=list)


@dataclass
class RssFilterRunSummary:
    """一次 RSS 筛选执行的汇总。"""

    user_id: int
    started_at: datetime
    finished_at: datetime
    total_items_scanned: int
    matched_count: int
    groups: List[RssGroupStat]
    feeds: List[str]
    keyword_file: str


# --------- 关键词加载（复用 trendradar）---------

def _load_frequency_words():
    """复用 trendradar 频率词加载，返回 (groups, filter_words, global_filters)。"""
    # frequency.py 顶层只导入 re/os/Path/typing，不会触发 trendradar/__init__ 副作用
    # 直接 file-loader 避免触发 trendradar 顶层 __init__中的 pytz 依赖
    import importlib.util
    from pathlib import Path

    fpath = (
        Path(__file__).resolve().parents[2]
        / "trendradar" / "core" / "frequency.py"
    )
    spec = importlib.util.spec_from_file_location("trendradar_core_frequency", str(fpath))
    if spec is None or spec.loader is None:  # pragma: no cover
        raise ImportError(f"无法加载 {fpath}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # 临时通过环境变量传入文件路径
    os.environ["FREQUENCY_WORDS_PATH"] = settings.FREQUENCY_WORDS_PATH
    groups, filter_words, global_filters = module.load_frequency_words()
    return groups, filter_words, global_filters, module.matches_word_groups, module._word_matches


# --------- 核心查询：取每平台最新快照及其标题 ---------

async def _fetch_latest_titles(
    db: AsyncSession, *, since: Optional[datetime] = None,
) -> List[SharedNewsTitle]:
    """获取最近一段时间内每个平台最新一次快照的标题。"""
    # 1) 找出每个平台最新的 snapshot.id
    plat_q = await db.execute(select(SharedNewsSnapshot.platform_id).distinct())
    platform_ids = [r[0] for r in plat_q.all()]

    snapshot_ids: List[int] = []
    snapshot_meta: Dict[int, SharedNewsSnapshot] = {}
    for pid in platform_ids:
        q = (
            select(SharedNewsSnapshot)
            .where(SharedNewsSnapshot.platform_id == pid)
        )
        if since is not None:
            q = q.where(SharedNewsSnapshot.fetched_at >= since)
        q = q.order_by(SharedNewsSnapshot.fetched_at.desc()).limit(1)
        snap = (await db.execute(q)).scalars().first()
        if snap is not None:
            snapshot_ids.append(snap.id)
            snapshot_meta[snap.id] = snap

    if not snapshot_ids:
        return []

    # 2) 取这些快照下的所有标题
    title_q = await db.execute(
        select(SharedNewsTitle)
        .where(SharedNewsTitle.snapshot_id.in_(snapshot_ids))
        .order_by(SharedNewsTitle.platform_id, SharedNewsTitle.rank)
    )
    titles = list(title_q.scalars().all())

    # 注入 platform_name 到 extra 临时字段（在调用方使用），通过 snapshot_meta 查
    for t in titles:
        snap = snapshot_meta.get(t.snapshot_id)
        if snap and (not t.extra or "_platform_name" not in (t.extra or {})):
            extra = dict(t.extra or {})
            extra["_platform_name"] = snap.platform_name
            t.extra = extra
    return titles


# --------- 主入口 ---------

async def run_filter_for_user(
    db: AsyncSession,
    *,
    user_id: int,
    lookback_hours: int = 24,
) -> FilterRunSummary:
    """对单用户执行一次关键词筛选。

    Args:
        db: 异步会话
        user_id: 用户 id
        lookback_hours: 仅考虑最近 N 小时内的快照（默认 24h）
    """
    started_at = datetime.now(timezone.utc)

    groups, filter_words, global_filters, matches_fn, _ = _load_frequency_words()
    logger.info(
        "filter_for_user user_id=%s 词组=%d 过滤词=%d 全局过滤=%d",
        user_id, len(groups), len(filter_words), len(global_filters),
    )

    since = started_at - timedelta(hours=max(lookback_hours, 1))
    # SQLite 写入 fetched_at 是 naive UTC，比较时也用 naive
    since_naive = since.replace(tzinfo=None)
    titles = await _fetch_latest_titles(db, since=since_naive)
    if not titles:
        logger.warning("filter_for_user user_id=%s 未找到 lookback %dh 内的快照", user_id, lookback_hours)

    # 平台聚合 & 群组匹配
    matched_groups: Dict[str, GroupStat] = {}
    platforms_seen: set[str] = set()
    matched_count = 0

    for t in titles:
        platforms_seen.add(t.platform_id)
        if not matches_fn(t.title, groups, filter_words, global_filters):
            continue
        matched_count += 1
        platform_name = (t.extra or {}).get("_platform_name") or t.platform_id

        # 找出哪些词组命中（一条 title 可能命中多个词组）
        for g in groups:
            single_group = [g]
            if matches_fn(t.title, single_group, filter_words, global_filters):
                key = g["group_key"]
                gs = matched_groups.get(key)
                if gs is None:
                    gs = GroupStat(
                        group_key=key,
                        display_name=g.get("display_name") or key,
                        count=0,
                    )
                    matched_groups[key] = gs
                gs.count += 1
                gs.titles.append(
                    FilteredTitle(
                        title=t.title,
                        url=t.url or "",
                        rank=t.rank,
                        platform_id=t.platform_id,
                        platform_name=platform_name,
                        fetched_at=t.fetched_at,
                    )
                )

    # 词组按命中数降序
    sorted_groups = sorted(matched_groups.values(), key=lambda x: x.count, reverse=True)

    # 应用 max_count 限制（来自配置）
    for g in groups:
        max_count = int(g.get("max_count") or 0)
        if max_count > 0:
            gs = matched_groups.get(g["group_key"])
            if gs and len(gs.titles) > max_count:
                gs.titles = gs.titles[:max_count]
                gs.count = len(gs.titles)

    finished_at = datetime.now(timezone.utc)
    summary = FilterRunSummary(
        user_id=user_id,
        started_at=started_at,
        finished_at=finished_at,
        total_titles_scanned=len(titles),
        matched_count=matched_count,
        groups=sorted_groups,
        platforms=sorted(platforms_seen),
        keyword_file=settings.FREQUENCY_WORDS_PATH,
    )
    logger.info(
        "filter_for_user user_id=%s 扫描=%d 命中=%d 词组=%d 用时=%.2fs",
        user_id, summary.total_titles_scanned, summary.matched_count,
        len(summary.groups), (finished_at - started_at).total_seconds(),
    )
    return summary


# --------- RSS 筛选：从 shared_rss_items 读取并匹配 ---------


async def _fetch_rss_items(
    db: AsyncSession, *, since: Optional[datetime] = None,
) -> List[tuple]:
    """获取最近一段时间内的 RSS 文章（含 feed 名称）。

    返回 (SharedRSSItem, feed_name) 元组列表。
    """
    q = select(SharedRSSItem, SharedRSSFeed.name).join(
        SharedRSSFeed, SharedRSSItem.feed_id == SharedRSSFeed.id,
    )
    if since is not None:
        q = q.where(SharedRSSItem.fetched_at >= since)
    q = q.order_by(SharedRSSItem.published_at.desc().nulls_last())
    rows = (await db.execute(q)).all()
    return [(item, feed_name) for item, feed_name in rows]


async def run_rss_filter_for_user(
    db: AsyncSession,
    *,
    user_id: int,
    lookback_hours: int = 24,
) -> RssFilterRunSummary:
    """对单用户执行一次 RSS 关键词筛选。

    逻辑与 run_filter_for_user 对称，但数据源为 shared_rss_items，
    使用相同的 frequency_words 关键词匹配。
    """
    started_at = datetime.now(timezone.utc)

    groups, filter_words, global_filters, matches_fn, _ = _load_frequency_words()
    logger.info(
        "rss_filter_for_user user_id=%s 词组=%d 过滤词=%d 全局过滤=%d",
        user_id, len(groups), len(filter_words), len(global_filters),
    )

    since = started_at - timedelta(hours=max(lookback_hours, 1))
    since_naive = since.replace(tzinfo=None)
    rows = await _fetch_rss_items(db, since=since_naive)
    if not rows:
        logger.warning(
            "rss_filter_for_user user_id=%s 未找到 lookback %dh 内的 RSS 条目",
            user_id, lookback_hours,
        )

    matched_groups: Dict[str, RssGroupStat] = {}
    feeds_seen: set[str] = set()
    matched_count = 0

    for item, feed_name in rows:
        feeds_seen.add(feed_name)
        if not matches_fn(item.title, groups, filter_words, global_filters):
            continue
        matched_count += 1

        # 找出哪些词组命中
        for g in groups:
            single_group = [g]
            if matches_fn(item.title, single_group, filter_words, global_filters):
                key = g["group_key"]
                gs = matched_groups.get(key)
                if gs is None:
                    gs = RssGroupStat(
                        group_key=key,
                        display_name=g.get("display_name") or key,
                        count=0,
                    )
                    matched_groups[key] = gs
                gs.count += 1
                gs.items.append(
                    RssFilteredItem(
                        title=item.title,
                        url=item.link or "",
                        feed_name=feed_name,
                        published_at=item.published_at,
                        summary=item.summary,
                    )
                )

    # 词组按命中数降序
    sorted_groups = sorted(matched_groups.values(), key=lambda x: x.count, reverse=True)

    # 应用 max_count 限制
    for g in groups:
        max_count = int(g.get("max_count") or 0)
        if max_count > 0:
            gs = matched_groups.get(g["group_key"])
            if gs and len(gs.items) > max_count:
                gs.items = gs.items[:max_count]
                gs.count = len(gs.items)

    finished_at = datetime.now(timezone.utc)
    summary = RssFilterRunSummary(
        user_id=user_id,
        started_at=started_at,
        finished_at=finished_at,
        total_items_scanned=len(rows),
        matched_count=matched_count,
        groups=sorted_groups,
        feeds=sorted(feeds_seen),
        keyword_file=settings.FREQUENCY_WORDS_PATH,
    )
    logger.info(
        "rss_filter_for_user user_id=%s 扫描=%d 命中=%d 词组=%d 用时=%.2fs",
        user_id, summary.total_items_scanned, summary.matched_count,
        len(summary.groups), (finished_at - started_at).total_seconds(),
    )
    return summary