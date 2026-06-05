"""crawl_service 烟雾测试（不联网）

通过 monkey-patch _run_crawl_sync 注入 mock 数据，验证：
1. SharedNewsSnapshot 行写入
2. SharedNewsTitle 行写入 + 唯一 hash
3. CrawlSummary 字段正确

用法：
    .venv/bin/python scripts/smoke_crawl_service.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# 确保工作目录在 sys.path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.db.session import get_session_factory  # noqa: E402
from app.services import crawl_service  # noqa: E402
from app.models.shared_news import SharedNewsSnapshot, SharedNewsTitle  # noqa: E402


async def main() -> int:
    # 注入 mock 数据，不发起网络请求
    def _fake_run_crawl_sync(platforms, request_interval, proxy_url):
        results = {
            "demo-platform": {
                "测试热点 A": {"ranks": [1], "url": "https://x.test/a", "mobileUrl": ""},
                "测试热点 B": {"ranks": [2, 3], "url": "https://x.test/b", "mobileUrl": ""},
            },
        }
        id_to_name = {"demo-platform": "演示平台"}
        return results, id_to_name, []

    crawl_service._run_crawl_sync = _fake_run_crawl_sync  # type: ignore[assignment]

    session_factory = get_session_factory()
    async with session_factory() as db:
        summary = await crawl_service.crawl_shared_news(
            db,
            platforms=[crawl_service.PlatformSpec(id="demo-platform", name="演示平台")],
            request_interval=0,
            proxy_url=None,
        )
        print(f"[summary] {summary}")
        assert summary.requested == 1
        assert summary.succeeded == 1
        assert summary.total_titles == 2
        assert len(summary.snapshot_ids) == 1
        snap_id = summary.snapshot_ids[0]

        # 校验落库
        snap = (
            await db.execute(
                select(SharedNewsSnapshot).where(SharedNewsSnapshot.id == snap_id)
            )
        ).scalar_one()
        assert snap.platform_id == "demo-platform"
        assert snap.title_count == 2
        print(f"[snapshot] id={snap.id} platform={snap.platform_id} count={snap.title_count}")

        titles = (
            await db.execute(
                select(SharedNewsTitle).where(SharedNewsTitle.snapshot_id == snap_id)
            )
        ).scalars().all()
        assert len(titles) == 2
        for t in titles:
            print(f"[title] rank={t.rank} hash={t.title_hash[:10]} title={t.title!r}")

        # 测试 latest 查询
        latest = await crawl_service.get_latest_snapshot_per_platform(db)
        print(f"[latest snapshots] {[(s.platform_id, s.id) for s in latest]}")
        assert any(s.id == snap_id for s in latest)

    print("OK ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))