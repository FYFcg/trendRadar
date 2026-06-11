"""跨数据源去重服务

在数据入库阶段对所有情报源的数据做去重处理，过滤不同源提供的相同内容。

去重策略（三层过滤）：
1. URL 精确匹配：canonical_url 相同 → 直接判定为重复
2. 标题精确匹配：title_clean 相同 → 判定为重复
3. 标题相似度匹配：title_clean 相似度 ≥ 阈值 → 判定为可能重复，
   可选调用 AI 语义验证做最终确认

去重规则：
- 保留排名更高（rank 更小）的条目
- 热榜条目优先于 RSS 条目
- 保留所有来源信息（合并到 extra.sources 列表）
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Set, Tuple

from app.services.normalizer_service import NormalizedItem

logger = logging.getLogger(__name__)

# 相似度阈值：超过此值视为可能重复
SIMILARITY_THRESHOLD = 0.75


@dataclass
class DedupGroup:
    """去重组：包含同一事件的所有条目"""
    canonical_url: str = ""
    title_clean: str = ""
    items: List[NormalizedItem] = field(default_factory=list)

    @property
    def best_item(self) -> Optional[NormalizedItem]:
        """选择最佳条目（排名最高、来源优先级最高）"""
        if not self.items:
            return None

        # 排序规则：
        # 1. 热榜条目优先于 RSS
        # 2. rank 更小优先
        # 3. 发布时间更晚优先
        def sort_key(item: NormalizedItem) -> Tuple:
            source_priority = 0 if item.source_type == "platform" else 1
            return (source_priority, item.rank, -(item.published_at.timestamp() if item.published_at else 0))

        sorted_items = sorted(self.items, key=sort_key)
        return sorted_items[0]


@dataclass
class CrossSourceDedupResult:
    """跨源去重结果"""
    total_input: int = 0
    total_output: int = 0
    duplicates_removed: int = 0
    url_dedup_count: int = 0       # URL 精确匹配去重数
    title_dedup_count: int = 0     # 标题精确匹配去重数
    similar_dedup_count: int = 0   # 相似度匹配去重数
    merged_groups: List[DedupGroup] = field(default_factory=list)


def _compute_similarity(a: str, b: str) -> float:
    """计算两个标准化标题的相似度"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _tokenize_for_jaccard(text: str) -> Set[str]:
    """简单分词用于 Jaccard 相似度计算"""
    tokens = set()
    # 英文按空格分词
    words = text.split()
    tokens.update(w for w in words if len(w) > 1)
    # 中文按 bigram
    chinese_chars = [c for c in text if '\u4e00' <= c <= '\u9fff']
    for i in range(len(chinese_chars) - 1):
        tokens.add(chinese_chars[i] + chinese_chars[i + 1])
    return tokens


def _jaccard_similarity(a: str, b: str) -> float:
    """Jaccard 词级相似度"""
    tokens_a = _tokenize_for_jaccard(a)
    tokens_b = _tokenize_for_jaccard(b)
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    return intersection / union if union > 0 else 0.0


def _combined_similarity(a: str, b: str) -> float:
    """综合相似度：取 SequenceMatcher 和 Jaccard 的加权平均"""
    seq_sim = _compute_similarity(a, b)
    jaccard_sim = _jaccard_similarity(a, b)
    # 偏向较高值
    return max(seq_sim, jaccard_sim) * 0.6 + (seq_sim + jaccard_sim) / 2 * 0.4


def dedup_cross_source(
    items: List[NormalizedItem],
    similarity_threshold: float = SIMILARITY_THRESHOLD,
) -> CrossSourceDedupResult:
    """对所有源的标准化条目做跨源去重。

    三层过滤策略：
    1. URL 精确匹配（canonical_url）
    2. 标题精确匹配（title_clean）
    3. 标题相似度匹配（combined_similarity ≥ threshold）

    Args:
        items: 所有源的标准化条目列表
        similarity_threshold: 相似度阈值

    Returns:
        CrossSourceDedupResult 去重结果
    """
    result = CrossSourceDedupResult(total_input=len(items))

    if not items:
        return result

    # ---- 第一层：URL 精确匹配 ----
    url_groups: Dict[str, DedupGroup] = {}
    url_deduped: List[NormalizedItem] = []

    for item in items:
        canonical = item.url_canonical
        if not canonical:
            url_deduped.append(item)
            continue

        if canonical in url_groups:
            url_groups[canonical].items.append(item)
            result.url_dedup_count += 1
        else:
            url_groups[canonical] = DedupGroup(
                canonical_url=canonical,
                title_clean=item.title_clean,
                items=[item],
            )

    # 收集 URL 去重后的条目
    for group in url_groups.values():
        best = group.best_item
        if best:
            # 合并来源信息
            sources = list({it.source_id for it in group.items})
            if len(sources) > 1:
                extra = dict(best.extra or {})
                extra["sources"] = sources
                best.extra = extra
            url_deduped.append(best)

    # ---- 第二层：标题精确匹配 ----
    title_groups: Dict[str, DedupGroup] = {}
    title_deduped: List[NormalizedItem] = []

    for item in url_deduped:
        tc = item.title_clean
        if not tc:
            title_deduped.append(item)
            continue

        if tc in title_groups:
            title_groups[tc].items.append(item)
            result.title_dedup_count += 1
        else:
            title_groups[tc] = DedupGroup(
                canonical_url=item.url_canonical,
                title_clean=tc,
                items=[item],
            )

    for group in title_groups.values():
        best = group.best_item
        if best:
            sources = list({it.source_id for it in group.items})
            existing_sources = (best.extra or {}).get("sources", [])
            all_sources = list(set(existing_sources + sources))
            if len(all_sources) > 1:
                extra = dict(best.extra or {})
                extra["sources"] = all_sources
                best.extra = extra
            title_deduped.append(best)
            result.merged_groups.append(group)

    # ---- 第三层：标题相似度匹配 ----
    # 使用 Union-Find 算法将相似条目归入同一簇
    n = len(title_deduped)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    # 两两比较相似度
    for i in range(n):
        for j in range(i + 1, n):
            sim = _combined_similarity(
                title_deduped[i].title_clean,
                title_deduped[j].title_clean,
            )
            if sim >= similarity_threshold:
                union(i, j)

    # 按簇分组
    clusters: Dict[int, List[int]] = defaultdict(list)
    for i in range(n):
        clusters[find(i)].append(i)

    # 从每个簇中选择最佳条目
    final_items: List[NormalizedItem] = []
    for root, indices in clusters.items():
        cluster_items = [title_deduped[i] for i in indices]
        if len(indices) > 1:
            # 多元素簇，需要合并
            group = DedupGroup(
                canonical_url=cluster_items[0].url_canonical,
                title_clean=cluster_items[0].title_clean,
                items=cluster_items,
            )
            best = group.best_item
            if best:
                sources = list({it.source_id for it in cluster_items})
                existing_sources = (best.extra or {}).get("sources", [])
                all_sources = list(set(existing_sources + sources))
                if len(all_sources) > 1:
                    extra = dict(best.extra or {})
                    extra["sources"] = all_sources
                    best.extra = extra
                final_items.append(best)
                result.similar_dedup_count += len(indices) - 1
                result.merged_groups.append(group)
            else:
                final_items.extend(cluster_items)
        else:
            final_items.append(cluster_items[0])

    result.total_output = len(final_items)
    result.duplicates_removed = result.total_input - result.total_output

    logger.info(
        "跨源去重: 输入=%d, 输出=%d, 去重=%d (URL=%d, 标题=%d, 相似=%d)",
        result.total_input, result.total_output, result.duplicates_removed,
        result.url_dedup_count, result.title_dedup_count, result.similar_dedup_count,
    )

    return final_items, result