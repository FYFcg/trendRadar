"""系统/调试端点

提供运维与开发调试用接口：
- POST /system/crawl: 手动触发一次共享热榜爬取（默认走 ARQ enqueue，
  也支持 inline=true 直接在请求线程内执行，便于本地无 Redis 调试）

⚠️ 当前未实现认证。M5 启用真实鉴权后，此 router 必须限定为 admin。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser, get_current_user, get_session
from app.models.shared_news import SharedNewsSnapshot

logger = logging.getLogger(__name__)
router = APIRouter()


class CrawlTriggerResponse(BaseModel):
    mode: str  # "queued" | "inline"
    job_id: Optional[str] = None
    summary: Optional[dict[str, Any]] = None
    detail: str = ""


@router.post("/crawl", response_model=CrawlTriggerResponse, status_code=status.HTTP_202_ACCEPTED)
async def trigger_shared_crawl(
    inline: bool = Query(
        False,
        description="true: 直接在当前请求中执行；false: 入队 ARQ（默认，需 worker 运行）",
    ),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> CrawlTriggerResponse:
    """手动触发一次共享热榜爬取。

    inline=true 时立即执行并返回 summary（适合本地无 Redis 时）。
    inline=false 时通过 ARQ 入队，要求 worker 已启动。
    """
    if inline:
        from app.services.crawl_service import crawl_shared_news

        try:
            summary = await crawl_shared_news(db)
        except Exception as exc:  # noqa: BLE001
            logger.exception("inline crawl 失败: %s", exc)
            raise HTTPException(status_code=500, detail=f"crawl failed: {exc}") from exc
        return CrawlTriggerResponse(
            mode="inline",
            summary={
                "requested": summary.requested,
                "succeeded": summary.succeeded,
                "failed": summary.failed,
                "failed_ids": summary.failed_ids,
                "total_titles": summary.total_titles,
                "snapshot_ids": summary.snapshot_ids,
                "duration_seconds": (summary.finished_at - summary.started_at).total_seconds(),
            },
            detail=f"inline crawl by user_id={user.id}",
        )

    # ARQ 入队模式
    try:
        from arq import create_pool
        from app.tasks.worker import _redis_settings  # noqa: WPS437

        pool = await create_pool(_redis_settings())
        try:
            job = await pool.enqueue_job("shared_news_crawl")
        finally:
            await pool.close()
        if job is None:
            raise HTTPException(status_code=503, detail="failed to enqueue (job already running?)")
        return CrawlTriggerResponse(
            mode="queued",
            job_id=str(job.job_id),
            detail=f"enqueued by user_id={user.id}; queue={settings.REDIS_URL}",
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("enqueue 失败: %s", exc)
        raise HTTPException(status_code=503, detail=f"enqueue failed: {exc}") from exc


# -------------------- 只读：平台 / RSS --------------------

class PlatformItem(BaseModel):
    id: str
    name: str
    enabled: bool = True
    last_fetched_at: Optional[datetime] = None
    titles_today: int = 0
    snapshots_today: int = 0


class RssFeedItem(BaseModel):
    name: str
    url: str
    enabled: bool = True


def _load_yaml() -> dict:
    import yaml
    try:
        with open(settings.CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return {}


def _today_naive_utc_bounds() -> tuple[datetime, datetime]:
    now_local = datetime.now().astimezone()
    start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return (
        start.astimezone(timezone.utc).replace(tzinfo=None),
        end.astimezone(timezone.utc).replace(tzinfo=None),
    )


@router.get("/platforms", response_model=List[PlatformItem])
async def list_platforms(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> List[PlatformItem]:
    """列出所有配置中的平台 + 今日抓取健康度。"""
    cfg = _load_yaml()
    sources = (cfg.get("platforms") or {}).get("sources") or []

    today_start, today_end = _today_naive_utc_bounds()

    last_rows = (await db.execute(
        select(
            SharedNewsSnapshot.platform_id,
            func.max(SharedNewsSnapshot.fetched_at).label("last_at"),
        ).group_by(SharedNewsSnapshot.platform_id)
    )).all()
    last_map: dict[str, datetime] = {pid: t for pid, t in last_rows}

    today_rows = (await db.execute(
        select(
            SharedNewsSnapshot.platform_id,
            func.count().label("snap_n"),
            func.coalesce(func.sum(SharedNewsSnapshot.title_count), 0).label("title_n"),
        )
        .where(
            SharedNewsSnapshot.fetched_at >= today_start,
            SharedNewsSnapshot.fetched_at < today_end,
        )
        .group_by(SharedNewsSnapshot.platform_id)
    )).all()
    today_map: dict[str, tuple[int, int]] = {
        pid: (int(snap_n or 0), int(title_n or 0)) for pid, snap_n, title_n in today_rows
    }

    out: List[PlatformItem] = []
    for s in sources:
        pid = (s or {}).get("id")
        if not pid:
            continue
        snap_n, title_n = today_map.get(pid, (0, 0))
        out.append(PlatformItem(
            id=str(pid),
            name=str((s or {}).get("name") or pid),
            enabled=bool((s or {}).get("enabled", True)),
            last_fetched_at=last_map.get(pid),
            titles_today=title_n,
            snapshots_today=snap_n,
        ))
    return out


@router.get("/rss-feeds", response_model=List[RssFeedItem])
async def list_rss_feeds(
    user: CurrentUser = Depends(get_current_user),
) -> List[RssFeedItem]:
    """列出所有 RSS 源（只读，从 config.yaml 读取）。"""
    cfg = _load_yaml()
    feeds = (cfg.get("rss") or {}).get("feeds") or []
    out: List[RssFeedItem] = []
    for f in feeds:
        if not f:
            continue
        url = (f or {}).get("url") or ""
        if not url:
            continue
        out.append(RssFeedItem(
            name=str((f or {}).get("name") or url),
            url=str(url),
            enabled=bool((f or {}).get("enabled", True)),
        ))
    return out


@router.post("/rss-crawl", response_model=CrawlTriggerResponse, status_code=status.HTTP_202_ACCEPTED)
async def trigger_shared_rss_crawl(
    inline: bool = Query(
        False,
        description="true: 直接在当前请求中执行；false: 入队 ARQ（默认，需 worker 运行）",
    ),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> CrawlTriggerResponse:
    """手动触发共享 RSS 抓取。"""
    if inline:
        from app.services.rss_service import crawl_shared_rss

        try:
            summary = await crawl_shared_rss(db)
        except Exception as exc:  # noqa: BLE001
            logger.exception("inline rss-crawl 失败: %s", exc)
            raise HTTPException(status_code=500, detail=f"rss crawl failed: {exc}") from exc
        return CrawlTriggerResponse(
            mode="inline",
            summary={
                "feeds_total": summary.feeds_total,
                "feeds_succeeded": summary.feeds_succeeded,
                "feeds_failed": summary.feeds_failed,
                "failed_urls": summary.failed_urls,
                "new_items": summary.new_items,
                "skipped_items": summary.skipped_items,
                "duration_seconds": (summary.finished_at - summary.started_at).total_seconds(),
            },
            detail=f"inline rss crawl by user_id={user.id}",
        )

    try:
        from arq import create_pool
        from app.tasks.worker import _redis_settings  # noqa: WPS437

        pool = await create_pool(_redis_settings())
        try:
            job = await pool.enqueue_job("shared_rss_crawl")
        finally:
            await pool.close()
        if job is None:
            raise HTTPException(status_code=503, detail="failed to enqueue rss crawl")
        return CrawlTriggerResponse(
            mode="queued",
            job_id=str(job.job_id),
            detail=f"enqueued by user_id={user.id}",
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("enqueue rss 失败: %s", exc)
        raise HTTPException(status_code=503, detail=f"enqueue failed: {exc}") from exc