"""AI 翻译服务（M4）

复用 CLI 端 trendradar/ai/translator.py 的 AITranslator，
对 Web API 端的 FilterRunSummary / RssFilterRunSummary 中的标题进行翻译。

集成点：user_pipeline 中 dedup → translate → build report
"""
from __future__ import annotations

import logging
from typing import List, Optional

from app.core.config import settings
from app.services.filter_service import (
    FilterRunSummary, GroupStat, FilteredTitle,
    RssFilterRunSummary, RssGroupStat, RssFilteredItem,
)

logger = logging.getLogger(__name__)


def _translate_group_titles(
    groups: List[GroupStat],
    translator,
) -> List[GroupStat]:
    """翻译热榜 GroupStat 中的标题。"""
    # 收集所有需要翻译的标题
    all_titles = []
    for g in groups:
        for t in g.titles:
            all_titles.append(t.title)

    if not all_titles:
        return groups

    # 批量翻译
    batch_result = translator.translate_batch(all_titles)
    if batch_result.fail_count == batch_result.total_count:
        logger.warning("AI 翻译全部失败，保留原始标题")
        return groups

    # 回填翻译结果
    idx = 0
    translated_groups = []
    for g in groups:
        translated_titles = []
        for t in g.titles:
            translated = t
            if idx < len(batch_result.results) and batch_result.results[idx].success:
                translated = FilteredTitle(
                    title=batch_result.results[idx].translated_text,
                    url=t.url,
                    rank=t.rank,
                    platform_id=t.platform_id,
                    platform_name=t.platform_name,
                    fetched_at=t.fetched_at,
                )
            translated_titles.append(translated)
            idx += 1
        translated_groups.append(GroupStat(
            group_key=g.group_key,
            display_name=g.display_name,
            count=g.count,
            titles=translated_titles,
        ))

    logger.info(
        "AI 翻译热榜标题: 成功=%d/%d",
        batch_result.success_count, batch_result.total_count,
    )
    return translated_groups


def _translate_rss_group_items(
    groups: List[RssGroupStat],
    translator,
) -> List[RssGroupStat]:
    """翻译 RSS RssGroupStat 中的标题和摘要。"""
    # 收集所有需要翻译的标题
    all_titles = []
    for g in groups:
        for item in g.items:
            all_titles.append(item.title)

    if not all_titles:
        return groups

    # 批量翻译
    batch_result = translator.translate_batch(all_titles)
    if batch_result.fail_count == batch_result.total_count:
        logger.warning("AI 翻译 RSS 标题全部失败，保留原始标题")
        return groups

    # 回填翻译结果
    idx = 0
    translated_groups = []
    for g in groups:
        translated_items = []
        for item in g.items:
            translated = item
            if idx < len(batch_result.results) and batch_result.results[idx].success:
                translated = RssFilteredItem(
                    title=batch_result.results[idx].translated_text,
                    url=item.url,
                    feed_name=item.feed_name,
                    published_at=item.published_at,
                    summary=item.summary,
                )
            translated_items.append(translated)
            idx += 1
        translated_groups.append(RssGroupStat(
            group_key=g.group_key,
            display_name=g.display_name,
            count=g.count,
            items=translated_items,
        ))

    logger.info(
        "AI 翻译 RSS 标题: 成功=%d/%d",
        batch_result.success_count, batch_result.total_count,
    )
    return translated_groups


def run_translation(
    summary: FilterRunSummary,
    rss_summary: Optional[RssFilterRunSummary] = None,
    *,
    translate_hotlist: bool = True,
    translate_rss: bool = True,
) -> tuple[FilterRunSummary, Optional[RssFilterRunSummary]]:
    """对筛选结果执行 AI 翻译。

    Args:
        summary: 热榜筛选结果
        rss_summary: RSS 筛选结果（可选）
        translate_hotlist: 是否翻译热榜标题
        translate_rss: 是否翻译 RSS 标题

    Returns:
        (translated_summary, translated_rss_summary)
    """
    if not settings.AI_TRANSLATION_ENABLED:
        return summary, rss_summary

    # 延迟导入，避免触发 trendradar 包的 __init__ 副作用
    from trendradar.ai.translator import AITranslator

    # 构造 AI 配置
    ai_config = {
        "MODEL": settings.AI_MODEL,
        "API_KEY": settings.AI_API_KEY,
        "API_BASE": settings.AI_BASE_URL,
        "TIMEOUT": settings.AI_TIMEOUT_SECONDS,
    }

    # 构造翻译配置
    translation_config = {
        "ENABLED": True,
        "LANGUAGE": settings.AI_TRANSLATION_LANGUAGE,
        "PROMPT_FILE": settings.AI_TRANSLATION_PROMPT_FILE,
        "SCOPE": {
            "HOTLIST": translate_hotlist,
            "RSS": translate_rss,
            "STANDALONE": True,
        },
    }

    translator = AITranslator(
        translation_config=translation_config,
        ai_config=ai_config,
    )

    # 翻译热榜
    translated_groups = summary.groups
    if translate_hotlist:
        translated_groups = _translate_group_titles(summary.groups, translator)

    translated_summary = FilterRunSummary(
        user_id=summary.user_id,
        started_at=summary.started_at,
        finished_at=summary.finished_at,
        total_titles_scanned=summary.total_titles_scanned,
        matched_count=summary.matched_count,
        groups=translated_groups,
        platforms=summary.platforms,
        keyword_file=summary.keyword_file,
    )

    # 翻译 RSS
    translated_rss_summary = rss_summary
    if rss_summary and translate_rss:
        translated_rss_groups = _translate_rss_group_items(rss_summary.groups, translator)
        translated_rss_summary = RssFilterRunSummary(
            user_id=rss_summary.user_id,
            started_at=rss_summary.started_at,
            finished_at=rss_summary.finished_at,
            total_items_scanned=rss_summary.total_items_scanned,
            matched_count=rss_summary.matched_count,
            groups=translated_rss_groups,
            feeds=rss_summary.feeds,
            keyword_file=rss_summary.keyword_file,
        )

    return translated_summary, translated_rss_summary