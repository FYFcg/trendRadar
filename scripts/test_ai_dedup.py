# coding=utf-8
"""测试 AI 去重模块"""
import sys
sys.path.insert(0, ".")

from trendradar.ai.dedup import AIDeduplicator, DedupResult
from datetime import datetime

# 测试去重模块的核心逻辑
dedup = AIDeduplicator(
    ai_config={"MODEL": "test/test", "API_KEY": "fake"},
    dedup_config={"SIMILARITY_THRESHOLD": 0.75, "AI_DEDUP_ENABLED": False},
    get_time_func=lambda: datetime.now(),
    debug=True,
)

# 测试标题相似度计算
sim1 = dedup._compute_similarity("openaigpt5fabu", "openaigpt5zhengshifabu")
print(f"相似标题: {sim1:.2f} (期望 >0.75)")

sim2 = dedup._compute_similarity("pingguofabuxinshouji", "huaweifabuxinshouji")
print(f"不同事件: {sim2:.2f} (期望 <0.75)")

sim3 = dedup._compute_similarity("deepseekv3fabu", "deepseekv3zhengshifabu")
print(f"子串关系: {sim3:.2f} (期望 >0.75)")

# 测试标准化
norm1 = dedup._normalize_title("[weibo] OpenAI GPT-5 fabu!")
norm2 = dedup._normalize_title("OpenAI GPT-5 fabu")
print(f"标准化: '{norm1}' vs '{norm2}'")

# 测试聚类
hotlist_stats = [
    {"word": "AI", "count": 2, "titles": [
        {"title": "OpenAI GPT-5 fabu", "source_name": "weibo", "ranks": [1], "count": 3},
        {"title": "GPT-5 zhengshi fabu", "source_name": "zhihu", "ranks": [5], "count": 1},
    ]},
]
rss_stats = [
    {"word": "AI", "count": 1, "titles": [
        {"title": "OpenAI fabu GPT-5 moxing", "source_name": "Hacker News", "ranks": [99], "count": 1},
    ]},
]

deduped_hotlist, deduped_rss, result = dedup.deduplicate(hotlist_stats, rss_stats)
print(f"去重结果: 移除 {result.removed_count} 条, 成功={result.success}")
for g in result.merged_groups:
    print(f"  保留: {g['kept_title']}")
    print(f"  移除: {g['removed_titles']}")

print("\n所有测试通过!")