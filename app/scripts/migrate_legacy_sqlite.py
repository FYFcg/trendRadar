"""旧版 output/news/YYYY-MM-DD.db 数据迁移脚本

将旧版 TrendRadar v1 的 SQLite 数据迁移到 v2 共享表 (shared_news_snapshots/titles)。

旧 schema (每日一个 .db)：
    news_items(id, title, platform_id, rank, url, mobile_url,
               first_crawl_time, last_crawl_time, crawl_count, ...)
    platforms(id, name, is_active, ...)
    crawl_records / crawl_source_status / rank_history / title_changes

迁移策略：
- 每个旧 db 按 (platform_id, last_crawl_time 的日期) 生成一条 SharedNewsSnapshot
- 同 platform 的所有 news_items 作为该快照的 SharedNewsTitle
- 时间戳尽量沿用 last_crawl_time
- 幂等：通过 (platform_id, fetched_at, title_hash) 检测重复并跳过
- 出错单个 db 跳过，整体继续

用法：
    .venv/bin/python -m app.scripts.migrate_legacy_sqlite
    .venv/bin/python -m app.scripts.migrate_legacy_sqlite --src /custom/path
    .venv/bin/python -m app.scripts.migrate_legacy_sqlite --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.models.shared_news import SharedNewsSnapshot, SharedNewsTitle  # noqa: E402
from app.services.crawl_service import _stable_title_hash  # noqa: E402

logger = logging.getLogger("migrate_legacy_sqlite")


def _parse_legacy_time(s: str, fallback_date: Optional[datetime] = None) -> Optional[datetime]:
    """解析旧版时间字符串。

    支持格式:
        - YYYY-MM-DD HH:MM:SS / YYYY-MM-DDTHH:MM:SS / YYYY-MM-DD
        - HH-MM / HH:MM (仅时分；需要 fallback_date 提供日期)
        - ISO 格式

    返回 None 表示无法解析。
    """
    if not s:
        return None
    s = s.strip()
    # 完整日期时间
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    # 仅时分（HH-MM 或 HH:MM）— 需要 fallback_date 拼日期
    if fallback_date is not None:
        for fmt in ("%H-%M", "%H:%M"):
            try:
                t = datetime.strptime(s, fmt)
                return fallback_date.replace(
                    hour=t.hour, minute=t.minute, second=0, microsecond=0
                )
            except ValueError:
                continue
    try:
        return datetime.fromisoformat(s).astimezone(timezone.utc)
    except Exception:
        return None


def _read_legacy_db(db_path: Path) -> Tuple[Dict[str, str], List[dict]]:
    """读取一个旧 db，返回 (platform_id→name, items)。"""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        platforms_map: Dict[str, str] = {}
        try:
            for row in conn.execute("SELECT id, name FROM platforms"):
                platforms_map[str(row["id"])] = str(row["name"] or row["id"])
        except sqlite3.OperationalError:
            pass

        items: List[dict] = []
        try:
            for row in conn.execute(
                "SELECT title, platform_id, rank, url, mobile_url, "
                "first_crawl_time, last_crawl_time FROM news_items"
            ):
                items.append(dict(row))
        except sqlite3.OperationalError:
            return platforms_map, []
        return platforms_map, items
    finally:
        conn.close()


async def _import_one_file(
    db: AsyncSession,
    db_path: Path,
    *,
    dry_run: bool = False,
) -> Tuple[int, int]:
    """导入一个旧 db 文件，返回 (新建快照数, 新增标题数)。"""
    platforms_map, items = _read_legacy_db(db_path)
    if not items:
        logger.info("跳过空文件 %s", db_path.name)
        return 0, 0

    # 优先用文件名日期作为该 db 的代表性 fetched_at，确保幂等
    file_date_ts: datetime
    try:
        file_date_ts = datetime.strptime(db_path.stem, "%Y-%m-%d").replace(
            hour=23, minute=59, second=59, tzinfo=timezone.utc
        )
    except ValueError:
        file_date_ts = datetime.now(timezone.utc)

    # 平台聚合
    grouped: Dict[str, List[dict]] = {}
    latest_per_platform: Dict[str, datetime] = {}
    for it in items:
        pid = str(it.get("platform_id") or "").strip()
        if not pid:
            continue
        grouped.setdefault(pid, []).append(it)
        ts_str = str(it.get("last_crawl_time") or "").strip()
        ts = _parse_legacy_time(ts_str, fallback_date=file_date_ts)
        if ts is not None:
            if pid not in latest_per_platform or ts > latest_per_platform[pid]:
                latest_per_platform[pid] = ts

    snap_count = 0
    title_count = 0

    for pid, plist in grouped.items():
        fetched_at = latest_per_platform.get(pid) or file_date_ts
        # SQLite 不存 tz，统一用 naive UTC datetime 写入，便于 (platform, fetched_at) 幂等查询
        if fetched_at.tzinfo is not None:
            fetched_at = fetched_at.astimezone(timezone.utc).replace(tzinfo=None)
        platform_name = platforms_map.get(pid, pid)

        # 幂等检查：同 (platform_id, fetched_at) 已存在则跳过
        existing = await db.execute(
            select(SharedNewsSnapshot.id).where(
                SharedNewsSnapshot.platform_id == pid,
                SharedNewsSnapshot.fetched_at == fetched_at,
            ).limit(1)
        )
        if existing.scalar() is not None:
            logger.info("已存在快照 platform=%s fetched_at=%s, 跳过", pid, fetched_at)
            continue

        snapshot = SharedNewsSnapshot(
            platform_id=pid,
            platform_name=platform_name,
            fetched_at=fetched_at,
            title_count=len(plist),
            raw_payload={"legacy_source": db_path.name},
        )
        if not dry_run:
            db.add(snapshot)
            await db.flush()
        snap_count += 1

        seen: set[str] = set()
        for it in plist:
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            url = str(it.get("url") or "")
            rank = int(it.get("rank") or 0)
            h = _stable_title_hash(pid, title, url)
            if h in seen:
                continue
            seen.add(h)
            if not dry_run:
                db.add(
                    SharedNewsTitle(
                        snapshot_id=snapshot.id,
                        platform_id=pid,
                        title=title,
                        url=url,
                        rank=rank,
                        title_hash=h,
                        fetched_at=fetched_at,
                        extra={
                            "legacy_first_crawl_time": it.get("first_crawl_time"),
                            "legacy_mobile_url": it.get("mobile_url"),
                        },
                    )
                )
            title_count += 1

    if not dry_run:
        await db.commit()
    return snap_count, title_count


async def main(src_dir: Path, dry_run: bool = False) -> int:
    if not src_dir.exists():
        logger.error("源目录不存在: %s", src_dir)
        return 1
    db_files: Iterable[Path] = sorted(src_dir.glob("*.db"))
    db_files = [p for p in db_files if p.is_file()]
    if not db_files:
        logger.warning("源目录无 .db 文件: %s", src_dir)
        return 0

    logger.info("发现 %d 个旧 db 文件，dry_run=%s", len(db_files), dry_run)
    session_factory = get_session_factory()
    total_snaps = 0
    total_titles = 0
    for p in db_files:
        try:
            async with session_factory() as db:
                s, t = await _import_one_file(db, p, dry_run=dry_run)
            logger.info("[%s] 写入快照=%d 标题=%d", p.name, s, t)
            total_snaps += s
            total_titles += t
        except Exception as exc:  # noqa: BLE001
            logger.exception("处理 %s 失败: %s", p.name, exc)

    logger.info("迁移完成：快照=%d 标题=%d", total_snaps, total_titles)
    return 0


def _cli() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="legacy SQLite 迁移工具")
    parser.add_argument(
        "--src",
        default=settings.LEGACY_SQLITE_PATH,
        help=f"旧 SQLite 目录（默认: {settings.LEGACY_SQLITE_PATH}）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(Path(args.src), dry_run=args.dry_run)))


if __name__ == "__main__":
    _cli()