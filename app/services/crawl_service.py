"""共享爬取服务

负责调度 trendradar.crawler 抓取热榜数据并写入共享表：
- shared_news_snapshots：每次抓取的快照（按平台维度）
- shared_news_titles：快照下的标题列表

设计原则：
- 全局共享：所有用户共用同一份爬取结果
- 异步友好：底层 requests 是同步的，使用 asyncio.to_thread 包装避免阻塞
- 幂等：同一 snapshot_id + title_hash 唯一约束，避免重复
- 数据清洗：爬取后对标题做标准化处理（去 HTML、统一时间/作者/来源）
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.shared_news import SharedNewsSnapshot, SharedNewsTitle


def _load_data_fetcher_class():
    """通过文件路径直接加载 fetcher.py，避免触发 trendradar 顶层 __init__ 中的副作用导入
    （顶层会 import AppContext，进而依赖 pytz 等本仓库 web 服务非必需的运行时包）。
    """
    import importlib.util
    from pathlib import Path

    fetcher_path = (
        Path(__file__).resolve().parents[2] / "trendradar" / "crawler" / "fetcher.py"
    )
    spec = importlib.util.spec_from_file_location(
        "trendradar_crawler_fetcher", str(fetcher_path)
    )
    if spec is None or spec.loader is None:  # pragma: no cover
        raise ImportError(f"无法加载 {fetcher_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DataFetcher

logger = logging.getLogger(__name__)


@dataclass
class PlatformSpec:
    id: str
    name: str


@dataclass
class CrawlSummary:
    started_at: datetime
    finished_at: datetime
    requested: int
    succeeded: int
    failed: int
    failed_ids: List[str]
    snapshot_ids: List[int]
    total_titles: int


def _stable_title_hash(platform_id: str, title: str, url: str) -> str:
    """对 (platform_id, 标题) 计算稳定 hash，用于一次快照内去重。

    URL 也参与，避免相同标题指向不同链接的极端情况。
    """
    payload = f"{platform_id}\x00{title.strip()}\x00{(url or '').strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_platform_specs_from_yaml() -> List[PlatformSpec]:
    """从 config/config.yaml 读取热榜平台清单。

    M2 阶段：所有用户共用一份平台列表，后续 M3 可以做用户级订阅。
    """
    try:
        with open(settings.CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        sources = (cfg.get("platforms") or {}).get("sources") or []
        result: List[PlatformSpec] = []
        for s in sources:
            pid = (s or {}).get("id")
            if not pid:
                continue
            result.append(PlatformSpec(id=str(pid), name=str((s or {}).get("name") or pid)))
        return result
    except FileNotFoundError:
        logger.warning("config.yaml 未找到，使用空平台清单")
        return []
    except Exception as exc:  # pragma: no cover
        logger.exception("读取 config.yaml 失败: %s", exc)
        return []


def _load_crawler_options_from_yaml() -> Tuple[int, Optional[str]]:
    """读取 advanced.crawler 配置，返回 (request_interval_ms, proxy_url)。"""
    try:
        with open(settings.CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        adv = (cfg.get("advanced") or {}).get("crawler") or {}
        interval = int(adv.get("request_interval", 2000))
        proxy = adv.get("default_proxy") if adv.get("use_proxy") else None
        return interval, proxy
    except Exception:
        return 2000, None


def _run_crawl_sync(
    platforms: List[PlatformSpec],
    request_interval: int,
    proxy_url: Optional[str],
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str], List[str]]:
    """同步执行爬取（在 to_thread 中调用）。"""
    DataFetcher = _load_data_fetcher_class()
    fetcher = DataFetcher(proxy_url=proxy_url)
    ids_list: List[Tuple[str, str]] = [(p.id, p.name) for p in platforms]
    return fetcher.crawl_websites(ids_list, request_interval=request_interval)


async def crawl_shared_news(
    db: AsyncSession,
    *,
    platforms: Optional[List[PlatformSpec]] = None,
    request_interval: Optional[int] = None,
    proxy_url: Optional[str] = None,
) -> CrawlSummary:
    """执行一次共享热榜爬取并写入数据库。

    Args:
        db: 异步会话
        platforms: 显式平台清单；为空则从 config.yaml 读取
        request_interval: 请求间隔（毫秒），为空则从 config.yaml 读取
        proxy_url: 代理地址，None 表示走配置；与 request_interval 同来源

    Returns:
        CrawlSummary 抓取摘要
    """
    started_at = datetime.now(timezone.utc)

    if platforms is None:
        platforms = _load_platform_specs_from_yaml()
    if request_interval is None or proxy_url is None:
        cfg_interval, cfg_proxy = _load_crawler_options_from_yaml()
        if request_interval is None:
            request_interval = cfg_interval
        if proxy_url is None:
            proxy_url = cfg_proxy

    if not platforms:
        logger.warning("crawl_shared_news: 平台清单为空，跳过")
        return CrawlSummary(
            started_at=started_at,
            finished_at=datetime.now(timezone.utc),
            requested=0,
            succeeded=0,
            failed=0,
            failed_ids=[],
            snapshot_ids=[],
            total_titles=0,
        )

    logger.info(
        "crawl_shared_news 开始: %d 个平台, interval=%dms, proxy=%s",
        len(platforms),
        request_interval,
        proxy_url or "-",
    )

    results, id_to_name, failed_ids = await asyncio.to_thread(
        _run_crawl_sync, platforms, request_interval, proxy_url
    )

    snapshot_ids: List[int] = []
    total_titles = 0
    fetched_at = datetime.now(timezone.utc)

    for platform_id, titles_dict in results.items():
        platform_name = id_to_name.get(platform_id, platform_id)

        snapshot = SharedNewsSnapshot(
            platform_id=platform_id,
            platform_name=platform_name,
            fetched_at=fetched_at,
            title_count=len(titles_dict),
            raw_payload=None,  # 暂不保存原始负载，后续按需开启
        )
        db.add(snapshot)
        await db.flush()  # 获取 snapshot.id

        seen_hashes: set[str] = set()
        for title, meta in titles_dict.items():
            url = (meta or {}).get("url") or ""
            mobile_url = (meta or {}).get("mobileUrl") or ""
            ranks = (meta or {}).get("ranks") or []
            rank = ranks[0] if ranks else 0

            # 数据清洗：标准化标题
            from app.services.normalizer_service import clean_title, normalize_url
            cleaned_title = clean_title(title)
            normalized_url, _ = normalize_url(url)

            title_hash = _stable_title_hash(platform_id, cleaned_title, normalized_url)
            if title_hash in seen_hashes:
                continue
            seen_hashes.add(title_hash)

            db.add(
                SharedNewsTitle(
                    snapshot_id=snapshot.id,
                    platform_id=platform_id,
                    title=cleaned_title,
                    url=normalized_url,
                    rank=rank,
                    title_hash=title_hash,
                    fetched_at=fetched_at,
                    extra={
                        "ranks": ranks,
                        "mobileUrl": mobile_url,
                        "original_title": title if title != cleaned_title else None,
                    },
                )
            )
            total_titles += 1

        snapshot_ids.append(snapshot.id)

    await db.commit()

    finished_at = datetime.now(timezone.utc)
    summary = CrawlSummary(
        started_at=started_at,
        finished_at=finished_at,
        requested=len(platforms),
        succeeded=len(results),
        failed=len(failed_ids),
        failed_ids=list(failed_ids),
        snapshot_ids=snapshot_ids,
        total_titles=total_titles,
    )
    logger.info(
        "crawl_shared_news 完成: 成功=%d, 失败=%d, 标题数=%d, 用时=%.1fs",
        summary.succeeded,
        summary.failed,
        summary.total_titles,
        (finished_at - started_at).total_seconds(),
    )
    return summary


async def get_latest_snapshot_per_platform(db: AsyncSession) -> List[SharedNewsSnapshot]:
    """获取每个平台最近一次快照（用户筛选阶段消费）。

    M2 仅提供基础查询，更复杂的范围/分页留到 M3。
    """
    # 用窗口函数在 SQLite 上不通用，这里采用简单做法：
    # 取所有平台 id，逐个查最新一条
    res = await db.execute(
        select(SharedNewsSnapshot.platform_id).distinct()
    )
    platform_ids = [row[0] for row in res.all()]
    snapshots: List[SharedNewsSnapshot] = []
    for pid in platform_ids:
        r = await db.execute(
            select(SharedNewsSnapshot)
            .where(SharedNewsSnapshot.platform_id == pid)
            .order_by(SharedNewsSnapshot.fetched_at.desc())
            .limit(1)
        )
        snap = r.scalars().first()
        if snap is not None:
            snapshots.append(snap)
    return snapshots