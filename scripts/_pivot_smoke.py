"""科技转向冒烟测试：触发一次真实爬取（热榜+RSS）+ 统计命中率"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, func
from app.db.session import get_session_factory
from app.services.crawl_service import crawl_shared_news
from app.services.rss_service import crawl_shared_rss
from app.models.shared_news import SharedNewsTitle
from app.models.shared_rss import SharedRSSItem


async def main():
    factory = get_session_factory()
    async with factory() as db:
        print("\n[1/3] 热榜爬取（13 平台）...")
        try:
            hot = await crawl_shared_news(db)
            print(f"  请求 {hot.requested}, 成功 {hot.succeeded}, 失败 {hot.failed}")
            print(f"  失败 ID: {hot.failed_ids}")
            print(f"  总标题数: {hot.total_titles}")
        except Exception as e:
            print(f"  爬取失败: {e}")

        print("\n[2/3] RSS 抓取（11 源）...")
        try:
            rss = await crawl_shared_rss(db)
            print(f"  请求 {rss.feeds_total}, 成功 {rss.feeds_succeeded}, 失败 {rss.feeds_failed}")
            print(f"  失败 URL: {rss.failed_urls}")
            print(f"  新增文章: {rss.new_items}")
        except Exception as e:
            print(f"  RSS 失败: {e}")

        print("\n[3/3] 数据统计（最近 24h）...")
        from datetime import datetime, timedelta, timezone
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

        # 热榜 by platform
        q1 = select(SharedNewsTitle.platform_id, func.count(SharedNewsTitle.id)).where(
            SharedNewsTitle.fetched_at >= cutoff
        ).group_by(SharedNewsTitle.platform_id)
        rows = (await db.execute(q1)).all()
        total_hot = sum(c for _, c in rows)
        print(f"\n  热榜 24h 标题数：{total_hot}")
        for sid, cnt in sorted(rows, key=lambda x: -x[1]):
            print(f"    {sid:30s} {cnt}")

        # RSS by feed_id
        q2 = select(SharedRSSItem.feed_id, func.count(SharedRSSItem.id)).where(
            SharedRSSItem.fetched_at >= cutoff
        ).group_by(SharedRSSItem.feed_id)
        rows2 = (await db.execute(q2)).all()
        total_rss = sum(c for _, c in rows2)
        print(f"\n  RSS 24h 文章数：{total_rss}")
        for fid, cnt in sorted(rows2, key=lambda x: -x[1]):
            print(f"    feed_id={fid:>4}  {cnt}")

        print(f"\n[summary] 总计 24h 数据：热榜 {total_hot} + RSS {total_rss} = {total_hot + total_rss}")


if __name__ == "__main__":
    asyncio.run(main())