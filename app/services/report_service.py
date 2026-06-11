"""用户报告生成服务（M3）

- 输入：filter_service.FilterRunSummary
- 输出：写入 user_reports 表，并返回 UserReport 实例
- HTML：自包含、轻量（<10KB），样式内联、无外部 JS
- AI 翻译/分析：由 translation_service 在 pipeline 中处理

报告模式（来自 user_preferences.report_mode）：
- daily: 当前命中数据（M3 默认实现）
- current: 与 daily 同实现（占位，M3 不区分）
- incremental: 仅显示与上一份报告对比的新增标题（M3 简化为对比上一份 user_report 的 title 集合）
"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from typing import Iterable, Optional, Set

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_preference import UserPreference
from app.models.user_report import UserReport
from app.services.filter_service import FilterRunSummary, GroupStat, FilteredTitle
from app.services.filter_service import (
    RssFilterRunSummary, RssGroupStat, RssFilteredItem,
)

logger = logging.getLogger(__name__)


# --------- HTML 渲染（自包含，最小化）---------

_HTML_BASE_CSS = """
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, "Microsoft YaHei", sans-serif; margin: 0; padding: 24px; color: #1f2328; background: #f6f8fa; line-height: 1.55; }
.container { max-width: 880px; margin: 0 auto; background: #fff; border-radius: 12px; padding: 28px 32px; box-shadow: 0 2px 12px rgba(0,0,0,0.04); }
h1 { margin: 0 0 8px; font-size: 24px; }
.meta { color: #6e7681; font-size: 13px; margin-bottom: 24px; }
.stats-row { display: flex; gap: 24px; margin: 16px 0 28px; flex-wrap: wrap; }
.stat-card { flex: 1; min-width: 130px; padding: 12px 16px; background: #f6f8fa; border-radius: 8px; }
.stat-card .num { font-size: 22px; font-weight: 600; color: #0969da; }
.stat-card .lbl { font-size: 12px; color: #6e7681; }
.group { margin: 28px 0; padding-top: 16px; border-top: 1px solid #d0d7de; }
.group h2 { font-size: 17px; margin: 0 0 12px; display: flex; align-items: center; gap: 8px; }
.group .badge { background: #ddf4ff; color: #0969da; padding: 2px 8px; border-radius: 10px; font-size: 12px; font-weight: 500; }
ul.titles { list-style: none; padding: 0; margin: 0; }
ul.titles li { padding: 8px 0; border-bottom: 1px dashed #eaeef2; display: flex; gap: 10px; align-items: baseline; }
ul.titles li:last-child { border-bottom: none; }
.rank { font-weight: 600; color: #6e7681; min-width: 28px; }
.title-text a { color: #1f2328; text-decoration: none; }
.title-text a:hover { color: #0969da; text-decoration: underline; }
.platform { color: #6e7681; font-size: 12px; margin-left: auto; flex-shrink: 0; }
.empty { text-align: center; padding: 40px 16px; color: #6e7681; }
.footer { margin-top: 32px; color: #8b949e; font-size: 12px; text-align: center; }
.section-title { font-size: 20px; margin: 36px 0 12px; padding-top: 20px; border-top: 2px solid #0969da; color: #0969da; }
.rss-group .rss-time { color: #6e7681; font-size: 12px; margin: 0 8px; }
""".strip()


def _esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def _render_group_block(group: GroupStat) -> str:
    items = []
    for t in group.titles:
        link_open = f'<a href="{_esc(t.url)}" target="_blank" rel="noopener">' if t.url else "<span>"
        link_close = "</a>" if t.url else "</span>"
        items.append(
            f'<li><span class="rank">#{t.rank}</span>'
            f'<span class="title-text">{link_open}{_esc(t.title)}{link_close}</span>'
            f'<span class="platform">{_esc(t.platform_name)}</span></li>'
        )
    return (
        f'<section class="group">'
        f'<h2>{_esc(group.display_name)} <span class="badge">{group.count} 条</span></h2>'
        f'<ul class="titles">{"".join(items)}</ul>'
        f'</section>'
    )


def _render_rss_group_block(group: RssGroupStat) -> str:
    """渲染单个 RSS 词组块。"""
    items = []
    for it in group.items:
        link_open = f'<a href="{_esc(it.url)}" target="_blank" rel="noopener">' if it.url else "<span>"
        link_close = "</a>" if it.url else "</span>"
        time_str = ""
        if it.published_at:
            time_str = f'<span class="rss-time">{_esc(it.published_at.strftime("%m-%d %H:%M"))}</span>'
        feed_str = f'<span class="platform">{_esc(it.feed_name)}</span>'
        items.append(
            f'<li><span class="title-text">{link_open}{_esc(it.title)}{link_close}</span>'
            f'{time_str}{feed_str}</li>'
        )
    return (
        f'<section class="group rss-group">'
        f'<h2>{_esc(group.display_name)} <span class="badge">{group.count} 条</span></h2>'
        f'<ul class="titles">{"".join(items)}</ul>'
        f'</section>'
    )


def _render_report_html(
    *, title: str, summary: FilterRunSummary, mode: str,
    rss_summary: Optional[RssFilterRunSummary] = None,
) -> str:
    body_blocks: list[str] = []
    if not summary.groups:
        body_blocks.append(
            '<div class="empty">本期未命中关键词，可能是爬取窗口内无相关热点。</div>'
        )
    else:
        for g in summary.groups:
            body_blocks.append(_render_group_block(g))

    # RSS 区域
    rss_blocks: list[str] = []
    if rss_summary is not None:
        if not rss_summary.groups:
            rss_blocks.append(
                '<div class="empty">本期 RSS 未命中关键词。</div>'
            )
        else:
            for g in rss_summary.groups:
                rss_blocks.append(_render_rss_group_block(g))

    generated_local = summary.finished_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")

    # 统计卡片
    stats_cards = (
        f"  <div class='stat-card'><div class='num'>{summary.total_titles_scanned}</div><div class='lbl'>扫描标题</div></div>"
        f"  <div class='stat-card'><div class='num'>{summary.matched_count}</div><div class='lbl'>热榜命中</div></div>"
        f"  <div class='stat-card'><div class='num'>{len(summary.groups)}</div><div class='lbl'>命中词组</div></div>"
        f"  <div class='stat-card'><div class='num'>{len(summary.platforms)}</div><div class='lbl'>覆盖平台</div></div>"
    )
    if rss_summary is not None:
        stats_cards += (
            f"  <div class='stat-card'><div class='num'>{rss_summary.total_items_scanned}</div><div class='lbl'>RSS 扫描</div></div>"
            f"  <div class='stat-card'><div class='num'>{rss_summary.matched_count}</div><div class='lbl'>RSS 命中</div></div>"
        )

    rss_section = ""
    if rss_summary is not None:
        rss_section = (
            f"<h2 class='section-title'>RSS 订阅</h2>"
            f"{''.join(rss_blocks)}"
        )

    return (
        f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{_esc(title)}</title>"
        f"<style>{_HTML_BASE_CSS}</style></head><body>"
        f"<div class='container'>"
        f"<h1>{_esc(title)}</h1>"
        f"<div class='meta'>模式: <b>{_esc(mode)}</b> · 生成于 {_esc(generated_local)}"
        f" · 用户 #{summary.user_id}</div>"
        f"<div class='stats-row'>{stats_cards}</div>"
        f"{''.join(body_blocks)}"
        f"{rss_section}"
        f"<div class='footer'>TrendRadar v2 · 关键词来源: {_esc(summary.keyword_file)}</div>"
        f"</div></body></html>"
    )


# --------- 增量模式：标题集合 diff ---------

async def _previous_title_set(
    db: AsyncSession, *, user_id: int, before: datetime,
) -> Set[str]:
    """读取该用户上一份报告的 title 集合（用于 incremental 模式）。"""
    q = (
        select(UserReport)
        .where(UserReport.user_id == user_id)
        .where(UserReport.generated_at < before)
        .order_by(UserReport.generated_at.desc())
        .limit(1)
    )
    prev = (await db.execute(q)).scalars().first()
    if prev is None:
        return set()
    s: Set[str] = set()
    for entry in (prev.summary or {}).get("groups") or []:
        for t in entry.get("titles") or []:
            s.add(t.get("title") or "")
    return s


def _filter_groups_by_titles(groups: Iterable[GroupStat], allowed: Set[str]) -> list[GroupStat]:
    """保留 titles 集合 ∩ allowed 的子集，返回新的 GroupStat 列表。"""
    out: list[GroupStat] = []
    for g in groups:
        kept = [t for t in g.titles if t.title in allowed]
        if not kept:
            continue
        out.append(GroupStat(
            group_key=g.group_key,
            display_name=g.display_name,
            count=len(kept),
            titles=kept,
        ))
    return out


# --------- 主入口 ---------

def _summary_to_jsonable(
    summary: FilterRunSummary,
    rss_summary: Optional[RssFilterRunSummary] = None,
) -> dict:
    """为持久化构造 JSON 友好版本。"""
    d: dict = {
        "user_id": summary.user_id,
        "started_at": summary.started_at.isoformat(),
        "finished_at": summary.finished_at.isoformat(),
        "total_titles_scanned": summary.total_titles_scanned,
        "matched_count": summary.matched_count,
        "platforms": summary.platforms,
        "keyword_file": summary.keyword_file,
        "groups": [
            {
                "group_key": g.group_key,
                "display_name": g.display_name,
                "count": g.count,
                "titles": [
                    {
                        "title": t.title,
                        "url": t.url,
                        "rank": t.rank,
                        "platform_id": t.platform_id,
                        "platform_name": t.platform_name,
                        "fetched_at": t.fetched_at.isoformat() if t.fetched_at else None,
                    }
                    for t in g.titles
                ],
            }
            for g in summary.groups
        ],
    }
    if rss_summary is not None:
        d["rss"] = {
            "total_items_scanned": rss_summary.total_items_scanned,
            "matched_count": rss_summary.matched_count,
            "feeds": rss_summary.feeds,
            "groups": [
                {
                    "group_key": g.group_key,
                    "display_name": g.display_name,
                    "count": g.count,
                    "items": [
                        {
                            "title": it.title,
                            "url": it.url,
                            "feed_name": it.feed_name,
                            "published_at": it.published_at.isoformat() if it.published_at else None,
                            "summary": it.summary,
                        }
                        for it in g.items
                    ],
                }
                for g in rss_summary.groups
            ],
        }
    return d


async def build_user_report(
    db: AsyncSession,
    *,
    user_id: int,
    summary: FilterRunSummary,
    mode: str = "daily",
    title: Optional[str] = None,
    rss_summary: Optional[RssFilterRunSummary] = None,
) -> UserReport:
    """根据 filter summary 生成 UserReport 并落库。"""
    effective_summary = summary

    if mode == "incremental":
        prev_titles = await _previous_title_set(
            db, user_id=user_id, before=summary.finished_at.replace(tzinfo=None),
        )
        if prev_titles:
            new_only_groups = _filter_groups_by_titles(
                summary.groups, allowed={t.title for g in summary.groups for t in g.titles} - prev_titles,
            )
            effective_summary = FilterRunSummary(
                user_id=summary.user_id,
                started_at=summary.started_at,
                finished_at=summary.finished_at,
                total_titles_scanned=summary.total_titles_scanned,
                matched_count=sum(g.count for g in new_only_groups),
                groups=new_only_groups,
                platforms=summary.platforms,
                keyword_file=summary.keyword_file,
            )
            logger.info(
                "incremental 模式：原命中=%d → 新增=%d",
                summary.matched_count, effective_summary.matched_count,
            )
        else:
            logger.info("incremental 模式：无历史报告，回退为完整内容")

    auto_title = title or f"TrendRadar 报告 · {effective_summary.finished_at.astimezone().strftime('%Y-%m-%d %H:%M')}"
    html_content = _render_report_html(
        title=auto_title, summary=effective_summary, mode=mode,
        rss_summary=rss_summary,
    )
    item_count = sum(g.count for g in effective_summary.groups)
    if rss_summary is not None:
        item_count += sum(g.count for g in rss_summary.groups)

    report = UserReport(
        user_id=user_id,
        mode=mode,
        title=auto_title,
        summary=_summary_to_jsonable(effective_summary, rss_summary=rss_summary),
        html_content=html_content,
        html_path=None,
        item_count=item_count,
        extra={"mode_requested": mode},
    )
    db.add(report)
    await db.flush()
    await db.commit()
    logger.info(
        "build_user_report user_id=%s report_id=%s item_count=%d html_len=%d",
        user_id, report.id, item_count, len(html_content),
    )
    return report


async def get_effective_report_mode(db: AsyncSession, user_id: int) -> str:
    """读取用户偏好的报告模式（默认 daily）。"""
    pref = (await db.execute(
        select(UserPreference).where(UserPreference.user_id == user_id)
    )).scalars().first()
    if pref is None:
        return "daily"
    return pref.report_mode or "daily"