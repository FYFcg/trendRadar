"""AI 跨数据源去重服务（M4）

复用 CLI 端 trendradar/ai/dedup.py 的 AIDeduplicator，
对 Web API 端的 FilterRunSummary / RssFilterRunSummary 做数据格式适配。

集成点：user_pipeline 中 filter → dedup → build report
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from app.core.config import settings
from app.services.filter_service import (
    FilterRunSummary, GroupStat, FilteredTitle,
    RssFilterRunSummary, RssGroupStat, RssFilteredItem,
)

logger = logging.getLogger(__name__)


def _summary_to_dedup_stats(summary: FilterRunSummary) -> List[dict]:
    """将 FilterRunSummary 转换为 AIDeduplicator 所需的 stats 格式。

    CLI 端 stats 格式: [{word, count, titles: [{title, url, rank, ...}]}]
    """
    stats = []
    for g in summary.groups:
        titles = []
        for t in g.titles:
            titles.append({
                "title": t.title,
                "url": t.url,
                "rank": t.rank,
                "platform_id": t.platform_id,
                "platform_name": t.platform_name,
                "fetched_at": t.fetched_at,
            })
        stats.append({
            "word": g.group_key,
            "count": g.count,
            "titles": titles,
        })
    return stats


def _rss_summary_to_dedup_stats(rss_summary: RssFilterRunSummary) -> List[dict]:
    """将 RssFilterRunSummary 转换为 AIDeduplicator 所需的 stats 格式。"""
    stats = []
    for g in rss_summary.groups:
        titles = []
        for item in g.items:
            titles.append({
                "title": item.title,
                "url": item.url,
                "feed_name": item.feed_name,
            })
        stats.append({
            "word": g.group_key,
            "count": g.count,
            "titles": titles,
        })
    return stats


def _dedup_stats_to_group_stats(
    deduped_stats: List[dict],
    original_groups: List[GroupStat],
) -> List[GroupStat]:
    """将去重后的 stats 转回 GroupStat 列表，保留原始 display_name 等元信息。"""
    from datetime import datetime as _dt

    group_map = {g.group_key: g for g in original_groups}
    result = []
    for stat in deduped_stats:
        key = stat.get("word", "")
        original = group_map.get(key)
        display_name = original.display_name if original else key
        titles = []
        for t in stat.get("titles", []):
            fetched_at = t.get("fetched_at")
            if not isinstance(fetched_at, _dt):
                fetched_at = (
                    original.titles[0].fetched_at
                    if original and original.titles
                    else _dt.now()
                )
            titles.append(FilteredTitle(
                title=t.get("title", ""),
                url=t.get("url", ""),
                rank=t.get("rank", 0),
                platform_id=t.get("platform_id", ""),
                platform_name=t.get("platform_name", ""),
                fetched_at=fetched_at,
            ))
        result.append(GroupStat(
            group_key=key,
            display_name=display_name,
            count=stat.get("count", len(titles)),
            titles=titles,
        ))
    return result


def _dedup_stats_to_rss_group_stats(
    deduped_stats: List[dict],
    original_groups: List[RssGroupStat],
) -> List[RssGroupStat]:
    """将去重后的 RSS stats 转回 RssGroupStat 列表。"""
    group_map = {g.group_key: g for g in original_groups}
    result = []
    for stat in deduped_stats:
        key = stat.get("word", "")
        original = group_map.get(key)
        display_name = original.display_name if original else key
        items = []
        for t in stat.get("titles", []):
            items.append(RssFilteredItem(
                title=t.get("title", ""),
                url=t.get("url", ""),
                feed_name=t.get("feed_name", ""),
                published_at=t.get("published_at"),
                summary=t.get("summary"),
            ))
        result.append(RssGroupStat(
            group_key=key,
            display_name=display_name,
            count=stat.get("count", len(items)),
            items=items,
        ))
    return result


def run_dedup(
    summary: FilterRunSummary,
    rss_summary: Optional[RssFilterRunSummary] = None,
) -> Tuple[FilterRunSummary, Optional[RssFilterRunSummary], int]:
    """对筛选结果执行跨数据源去重。

    Args:
        summary: 热榜筛选结果
        rss_summary: RSS 筛选结果（可选）

    Returns:
        (deduped_summary, deduped_rss_summary, removed_count)
    """
    if not settings.AI_DEDUP_ENABLED:
        return summary, rss_summary, 0

    # 延迟导入，避免触发 trendradar 包的 __init__ 副作用
    from trendradar.ai.dedup import AIDeduplicator

    # 构造 AI 配置
    ai_config = {
        "MODEL": settings.AI_MODEL,
        "API_KEY": settings.AI_API_KEY,
        "API_BASE": settings.AI_BASE_URL,
        "TIMEOUT": settings.AI_TIMEOUT_SECONDS,
    }

    # 构造去重配置
    dedup_config = {
        "ENABLED": True,
        "SIMILARITY_THRESHOLD": settings.AI_DEDUP_SIMILARITY_THRESHOLD,
        "AI_DEDUP_ENABLED": settings.AI_DEDUP_SEMANTIC_ENABLED,
        "AI_DEDUP_THRESHOLD": settings.AI_DEDUP_SEMANTIC_THRESHOLD,
        "AI_DEDUP_BATCH_SIZE": settings.AI_DEDUP_SEMANTIC_BATCH_SIZE,
    }

    deduplicator = AIDeduplicator(
        ai_config=ai_config,
        dedup_config=dedup_config,
        get_time_func=lambda: __import__("datetime").datetime.now(),
        debug=False,
    )

    # 转换数据格式
    hotlist_stats = _summary_to_dedup_stats(summary)
    rss_stats = _rss_summary_to_dedup_stats(rss_summary) if rss_summary else None

    # 执行去重
    deduped_hotlist, deduped_rss, dedup_result = deduplicator.deduplicate(
        hotlist_stats, rss_stats,
    )

    # 转回 dataclass 格式
    deduped_groups = _dedup_stats_to_group_stats(deduped_hotlist, summary.groups)
    deduped_summary = FilterRunSummary(
        user_id=summary.user_id,
        started_at=summary.started_at,
        finished_at=summary.finished_at,
        total_titles_scanned=summary.total_titles_scanned,
        matched_count=sum(g.count for g in deduped_groups),
        groups=deduped_groups,
        platforms=summary.platforms,
        keyword_file=summary.keyword_file,
    )

    deduped_rss_summary = None
    if rss_summary and deduped_rss is not None:
        deduped_rss_groups = _dedup_stats_to_rss_group_stats(deduped_rss, rss_summary.groups)
        deduped_rss_summary = RssFilterRunSummary(
            user_id=rss_summary.user_id,
            started_at=rss_summary.started_at,
            finished_at=rss_summary.finished_at,
            total_items_scanned=rss_summary.total_items_scanned,
            matched_count=sum(g.count for g in deduped_rss_groups),
            groups=deduped_rss_groups,
            feeds=rss_summary.feeds,
            keyword_file=rss_summary.keyword_file,
        )

    removed = dedup_result.removed_count if dedup_result.success else 0
    if removed > 0:
        logger.info("AI 去重移除 %d 条跨源重复条目", removed)

    return deduped_summary, deduped_rss_summary, removed