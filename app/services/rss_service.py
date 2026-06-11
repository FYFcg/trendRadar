"""共享 RSS 抓取服务（M7+）

负责从 config/config.yaml 中的 rss.feeds 抓取订阅源，落库到：
- shared_rss_feeds：源（按 URL 唯一）
- shared_rss_items：文章（按 feed_id + guid 唯一）

设计原则：
- 全局共享：所有用户共用同一份 RSS 抓取结果
- 异步友好：feedparser 是同步库，使用 asyncio.to_thread 避免阻塞
- 幂等：(feed_id, guid) 唯一约束去重；feed 通过 URL upsert
- 容错：feedparser 缺失时整体回退 NOOP（仅记 warning，不中断 worker）
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.shared_rss import SharedRSSFeed, SharedRSSItem

logger = logging.getLogger(__name__)


@dataclass
class RssCrawlSummary:
    started_at: datetime
    finished_at: datetime
    feeds_total: int
    feeds_succeeded: int
    feeds_failed: int
    failed_urls: List[str]
    new_items: int
    skipped_items: int
    per_feed_new_items: Dict[str, int] = None  # feed_name → new_items count


def _load_feed_specs_from_yaml() -> List[Dict[str, Any]]:
    """从 config/config.yaml 读取 rss.feeds 列表。"""
    try:
        with open(settings.CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except FileNotFoundError:
        logger.warning("config 文件不存在: %s", settings.CONFIG_PATH)
        return []
    feeds = (cfg.get("rss") or {}).get("feeds") or []
    out: List[Dict[str, Any]] = []
    for f in feeds:
        if not f:
            continue
        url = (f or {}).get("url") or ""
        if not url:
            continue
        out.append({
            "name": str((f or {}).get("name") or url),
            "url": str(url),
            "enabled": bool((f or {}).get("enabled", True)),
        })
    return out


def _parse_published(entry: Any) -> Optional[datetime]:
    """从 feedparser entry 提取发布时间（UTC datetime）。"""
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        ts = getattr(entry, key, None) or (entry.get(key) if isinstance(entry, dict) else None)
        if ts:
            try:
                # ts 是 time.struct_time（UTC）
                import calendar
                return datetime.fromtimestamp(calendar.timegm(ts), tz=timezone.utc)
            except Exception:  # noqa: BLE001
                continue
    return None


def _entry_guid(entry: Any) -> str:
    """从 entry 提取稳定 guid，回退到 link/title。"""
    for key in ("id", "guid"):
        v = getattr(entry, key, None) or (entry.get(key) if isinstance(entry, dict) else None)
        if v:
            return str(v)[:512]
    link = getattr(entry, "link", None) or (entry.get("link") if isinstance(entry, dict) else None)
    if link:
        return str(link)[:512]
    title = getattr(entry, "title", None) or (entry.get("title") if isinstance(entry, dict) else None)
    return str(title or "")[:512]


def _fetch_feed_sync(url: str, timeout: int = 15) -> List[Dict[str, Any]]:
    """同步抓取并解析 RSS（feedparser）。返回标准化 dict 列表。

    feedparser 缺失或网络失败时抛出异常，由上层捕获记日志。

    实现说明：先用 requests 取 bytes 再交给 feedparser，避免
    feedparser 内部 xml.sax.make_parser(PREFERRED_XML_PARSERS) 在
    Python 3.12 macOS 下抛 "No parsers found"（drv_libxml2 已不可用）。
    """
    import feedparser  # 延迟导入：缺包时仅本任务降级
    import requests as _requests

    headers = {
        "User-Agent": "TrendRadar/2.0 RSS Reader (+https://github.com/trendradar)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
    }
    resp = _requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)
    # bozo=1 + bozo_exception 仍可能有可用 entries，先尝试再判断
    items: List[Dict[str, Any]] = []
    for entry in (parsed.entries or []):
        title = (getattr(entry, "title", None) or "").strip()
        if not title:
            continue
        items.append({
            "guid": _entry_guid(entry),
            "title": title[:2000],
            "link": (getattr(entry, "link", None) or "").strip()[:2000],
            "summary": (getattr(entry, "summary", None) or "").strip()[:5000] or None,
            "published_at": _parse_published(entry),
        })
    return items


async def _upsert_feed(db: AsyncSession, *, name: str, url: str, enabled: bool) -> SharedRSSFeed:
    """按 url 唯一插入/更新 SharedRSSFeed。"""
    existing = (await db.execute(
        select(SharedRSSFeed).where(SharedRSSFeed.url == url)
    )).scalar_one_or_none()
    if existing is not None:
        if existing.name != name or existing.enabled != enabled:
            existing.name = name
            existing.enabled = enabled
        return existing
    feed = SharedRSSFeed(name=name, url=url, enabled=enabled)
    db.add(feed)
    await db.flush()
    return feed


async def crawl_shared_rss(
    db: AsyncSession,
    *,
    feed_names: Optional[List[str]] = None,
) -> RssCrawlSummary:
    """共享 RSS 抓取入口。

    Args:
        db: 异步会话
        feed_names: 需要抓取的 feed 名称列表；为空则抓取所有启用的 feed
    """
    started_at = datetime.now(timezone.utc)
    specs = _load_feed_specs_from_yaml()
    enabled_specs = [s for s in specs if s["enabled"]]

    # 如果指定了 feed_names，只抓取这些 feed
    if feed_names is not None:
        name_set = set(feed_names)
        enabled_specs = [s for s in enabled_specs if s["name"] in name_set]

    # feedparser 缺失保护：整体降级
    try:
        import feedparser  # noqa: F401
    except ImportError:
        logger.warning(
            "feedparser 未安装，shared_rss_crawl 跳过。pip install feedparser 后启用。"
        )
        finished_at = datetime.now(timezone.utc)
        return RssCrawlSummary(
            started_at=started_at, finished_at=finished_at,
            feeds_total=len(enabled_specs), feeds_succeeded=0,
            feeds_failed=0, failed_urls=[],
            new_items=0, skipped_items=0,
        )

    feeds_succeeded = 0
    feeds_failed = 0
    failed_urls: List[str] = []
    new_items = 0
    skipped_items = 0
    per_feed_new_items: Dict[str, int] = {}

    for spec in enabled_specs:
        url = spec["url"]
        try:
            entries = await asyncio.to_thread(_fetch_feed_sync, url)
        except Exception as exc:  # noqa: BLE001
            feeds_failed += 1
            failed_urls.append(url)
            logger.warning("RSS 抓取失败 %s: %s", url, exc)
            continue

        feed_row = await _upsert_feed(
            db, name=spec["name"], url=url, enabled=True,
        )

        # 已存在的 guid 集合，避免逐条 SELECT
        existing_guids = set((await db.execute(
            select(SharedRSSItem.guid).where(SharedRSSItem.feed_id == feed_row.id)
        )).scalars().all())

        feed_new_items = 0  # 本 feed 新增条目数
        for ent in entries:
            guid = ent["guid"]
            if not guid or guid in existing_guids:
                skipped_items += 1
                continue

            # 数据清洗：标准化标题、URL、摘要
            from app.services.normalizer_service import clean_title, normalize_url, clean_summary
            cleaned_title = clean_title(ent["title"])
            normalized_link, _ = normalize_url(ent["link"] or "")
            cleaned_summary = clean_summary(ent["summary"])

            db.add(SharedRSSItem(
                feed_id=feed_row.id,
                guid=guid,
                title=cleaned_title,
                link=normalized_link,
                summary=cleaned_summary,
                published_at=ent["published_at"],
            ))
            existing_guids.add(guid)
            new_items += 1
            feed_new_items += 1

        per_feed_new_items[spec["name"]] = feed_new_items
        feed_row.last_fetched_at = datetime.now(timezone.utc)
        feeds_succeeded += 1
        await db.flush()

    await db.commit()
    finished_at = datetime.now(timezone.utc)

    return RssCrawlSummary(
        started_at=started_at,
        finished_at=finished_at,
        feeds_total=len(enabled_specs),
        feeds_succeeded=feeds_succeeded,
        feeds_failed=feeds_failed,
        failed_urls=failed_urls,
        new_items=new_items,
        skipped_items=skipped_items,
        per_feed_new_items=per_feed_new_items,
    )