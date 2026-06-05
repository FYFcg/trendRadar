# coding=utf-8
"""
AI 跨数据源去重模块

解决不同数据源（热榜+RSS）中相同事件以不同标题重复出现的问题。
采用两阶段策略：
1. 轻量级：基于标题相似度的快速去重（编辑距离 + Jaccard）
2. 语义级：调用 AI 判断标题是否描述同一事件（可选，更精准）

设计原则：
- 不修改现有数据结构，仅在报告生成前做后处理
- 去重后保留信息最丰富的条目（来源多、排名高、时间跨度大）
- 支持配置化：可独立开关、可调阈值
"""

import json
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from trendradar.ai.client import AIClient


@dataclass
class DedupResult:
    """去重结果"""
    items: List[Dict] = field(default_factory=list)  # 去重后的条目列表
    removed_count: int = 0                             # 被合并移除的条目数
    merged_groups: List[Dict] = field(default_factory=list)  # 合并详情 [{kept, removed, reason}]
    success: bool = False
    error: str = ""


class AIDeduplicator:
    """AI 跨数据源去重器"""

    def __init__(
        self,
        ai_config: Dict[str, Any],
        dedup_config: Dict[str, Any],
        get_time_func: Callable,
        debug: bool = False,
    ):
        self.ai_config = ai_config
        self.dedup_config = dedup_config
        self.get_time_func = get_time_func
        self.debug = debug

        # 去重参数
        self.similarity_threshold = dedup_config.get("SIMILARITY_THRESHOLD", 0.75)
        self.ai_dedup_enabled = dedup_config.get("AI_DEDUP_ENABLED", False)
        self.ai_dedup_threshold = dedup_config.get("AI_DEDUP_THRESHOLD", 0.85)
        self.ai_batch_size = dedup_config.get("AI_DEDUP_BATCH_SIZE", 50)

        # AI 客户端（仅在 ai_dedup_enabled 时使用）
        self.client = None
        if self.ai_dedup_enabled:
            self.client = AIClient(ai_config)

    def deduplicate(
        self,
        hotlist_stats: List[Dict],
        rss_stats: Optional[List[Dict]] = None,
    ) -> Tuple[List[Dict], Optional[List[Dict]], DedupResult]:
        """
        对热榜和 RSS 统计结果进行跨数据源去重

        Args:
            hotlist_stats: 热榜统计结果 [{word, count, titles: [...]}]
            rss_stats: RSS 统计结果（格式同上，可选）

        Returns:
            (deduped_hotlist, deduped_rss, dedup_result)
        """
        result = DedupResult()

        # 1. 收集所有条目，标记来源
        all_items = self._collect_all_items(hotlist_stats, rss_stats)
        if not all_items:
            result.success = True
            return hotlist_stats, rss_stats, result

        if self.debug:
            print(f"[去重] 收集到 {len(all_items)} 条条目（热榜+RSS）")

        # 2. 第一阶段：基于相似度的快速聚类
        clusters = self._similarity_cluster(all_items)

        if self.debug:
            multi_clusters = [c for c in clusters if len(c) > 1]
            print(f"[去重] 相似度聚类: {len(clusters)} 个簇, {len(multi_clusters)} 个多元素簇")

        # 3. 第二阶段（可选）：AI 语义判断
        if self.ai_dedup_enabled and self.client:
            clusters = self._ai_verify_clusters(clusters)

        # 4. 从每个簇中选择最佳条目，合并其余
        kept_items, removed_items, merged_groups = self._merge_clusters(clusters)

        result.removed_count = len(removed_items)
        result.merged_groups = merged_groups
        result.success = True

        if result.removed_count > 0:
            print(f"[去重] 合并 {result.removed_count} 条重复条目")

        # 5. 重建 stats 结构
        deduped_hotlist = self._rebuild_stats(hotlist_stats, kept_items, "hotlist")
        deduped_rss = self._rebuild_stats(rss_stats, kept_items, "rss") if rss_stats else None

        return deduped_hotlist, deduped_rss, result

    def _collect_all_items(
        self,
        hotlist_stats: List[Dict],
        rss_stats: Optional[List[Dict]],
    ) -> List[Dict]:
        """收集所有条目，添加来源标记和全局唯一 ID"""
        items = []
        idx = 0

        for stat in hotlist_stats:
            word = stat.get("word", "")
            for title_data in stat.get("titles", []):
                item = dict(title_data)
                item["_dedup_id"] = idx
                item["_source_type"] = "hotlist"
                item["_keyword"] = word
                items.append(item)
                idx += 1

        if rss_stats:
            for stat in rss_stats:
                word = stat.get("word", "")
                for title_data in stat.get("titles", []):
                    item = dict(title_data)
                    item["_dedup_id"] = idx
                    item["_source_type"] = "rss"
                    item["_keyword"] = word
                    items.append(item)
                    idx += 1

        return items

    def _similarity_cluster(self, items: List[Dict]) -> List[List[Dict]]:
        """
        基于标题相似度进行聚类

        使用 Union-Find 算法，将相似度超过阈值的条目归入同一簇。
        """
        n = len(items)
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

        # 预处理：提取标题的标准化形式
        normalized_titles = []
        for item in items:
            title = item.get("title", "")
            normalized_titles.append(self._normalize_title(title))

        # 两两比较相似度
        for i in range(n):
            for j in range(i + 1, n):
                sim = self._compute_similarity(normalized_titles[i], normalized_titles[j])
                if sim >= self.similarity_threshold:
                    union(i, j)

        # 按簇分组
        clusters_map: Dict[int, List[Dict]] = {}
        for i in range(n):
            root = find(i)
            if root not in clusters_map:
                clusters_map[root] = []
            clusters_map[root].append(items[i])

        return list(clusters_map.values())

    def _normalize_title(self, title: str) -> str:
        """标准化标题：去除常见前缀、标点、空格，转小写"""
        import re
        # 去除来源标记 [xxx]
        title = re.sub(r'\[.*?\]', '', title)
        # 去除标点符号（保留中文、英文、数字）
        title = re.sub(r'[^\w\u4e00-\u9fff]', '', title)
        # 转小写
        title = title.lower().strip()
        return title

    def _compute_similarity(self, title_a: str, title_b: str) -> float:
        """
        计算两个标题的综合相似度

        结合多种度量：
        1. SequenceMatcher（编辑距离类）
        2. Jaccard 词级相似度
        3. 包含关系检测（一个标题是另一个的子串）
        4. 词袋相似度（忽略词序，只看词汇重叠）
        """
        if not title_a or not title_b:
            return 0.0

        # 完全相同
        if title_a == title_b:
            return 1.0

        # 包含关系：短标题是长标题的子串
        short, long = (title_a, title_b) if len(title_a) <= len(title_b) else (title_b, title_a)
        if short in long and len(short) >= len(long) * 0.5:
            return 0.9

        # SequenceMatcher 相似度
        seq_ratio = SequenceMatcher(None, title_a, title_b).ratio()

        # Jaccard 词级相似度（中文按字，英文按空格分词）
        words_a = self._tokenize(title_a)
        words_b = self._tokenize(title_b)
        if words_a and words_b:
            intersection = len(words_a & words_b)
            union = len(words_a | words_b)
            jaccard = intersection / union if union > 0 else 0.0
        else:
            jaccard = 0.0

        # 词袋相似度（忽略词序，只看词汇重叠比例）
        # 对中文按 bigram 分词，对英文按单词分词
        bow_a = self._bag_of_words(title_a)
        bow_b = self._bag_of_words(title_b)
        if bow_a and bow_b:
            # 计算词汇重叠率：重叠词数 / 较短标题的词数
            overlap = len(bow_a & bow_b)
            shorter_len = min(len(bow_a), len(bow_b))
            bow_sim = overlap / shorter_len if shorter_len > 0 else 0.0
        else:
            bow_sim = 0.0

        # 综合评分：取三者最大值，再与均值加权
        max_sim = max(seq_ratio, jaccard, bow_sim)
        avg_sim = (seq_ratio + jaccard + bow_sim) / 3

        # 如果任一度量非常高，直接采用
        if max_sim >= 0.85:
            return max_sim

        # 否则取加权平均（偏向较高值）
        return max_sim * 0.6 + avg_sim * 0.4

    def _tokenize(self, text: str) -> Set[str]:
        """简单分词：中文按单字，英文按空格分词"""
        tokens = set()
        # 英文单词
        import re
        english_words = re.findall(r'[a-z0-9]+', text)
        tokens.update(english_words)
        # 中文字符（bigram）
        chinese_chars = re.findall(r'[\u4e00-\u9fff]', text)
        for i in range(len(chinese_chars) - 1):
            tokens.add(chinese_chars[i] + chinese_chars[i + 1])
        # 也加入单字
        tokens.update(chinese_chars)
        return tokens

    def _bag_of_words(self, text: str) -> Set[str]:
        """
        词袋分词：用于忽略词序的相似度计算

        中文按 bigram 分词，英文按单词分词。
        与 _tokenize 的区别：不加入单字，只保留有意义的词/词组。
        """
        import re
        tokens = set()
        # 英文单词
        english_words = re.findall(r'[a-z0-9]+', text)
        tokens.update(english_words)
        # 中文 bigram（相邻两字组合）
        chinese_chars = re.findall(r'[\u4e00-\u9fff]', text)
        for i in range(len(chinese_chars) - 1):
            tokens.add(chinese_chars[i] + chinese_chars[i + 1])
        return tokens

    def _ai_verify_clusters(self, clusters: List[List[Dict]]) -> List[List[Dict]]:
        """
        用 AI 验证相似度聚类结果，拆分误合并的簇

        对于多元素簇，将标题对发送给 AI 判断是否描述同一事件。
        """
        verified_clusters = []
        ai_checked_pairs = 0

        for cluster in clusters:
            if len(cluster) <= 1:
                verified_clusters.append(cluster)
                continue

            # 对簇内所有对进行 AI 判断
            # 使用邻接表记录"确认相同"的对
            n = len(cluster)
            confirmed_same = [[False] * n for _ in range(n)]
            for i in range(n):
                confirmed_same[i][i] = True

            # 收集需要 AI 判断的对
            pairs_to_check = []
            pair_indices = []
            for i in range(n):
                for j in range(i + 1, n):
                    title_a = cluster[i].get("title", "")
                    title_b = cluster[j].get("title", "")
                    sim = self._compute_similarity(
                        self._normalize_title(title_a),
                        self._normalize_title(title_b),
                    )
                    # 只对相似度在阈值附近的对做 AI 验证
                    if sim >= self.ai_dedup_threshold * 0.8:
                        pairs_to_check.append((title_a, title_b))
                        pair_indices.append((i, j))

            if not pairs_to_check:
                # 没有需要验证的对，保留原簇
                verified_clusters.append(cluster)
                continue

            # 批量调用 AI 判断
            same_pairs = self._ai_batch_check_same_event(pairs_to_check)
            ai_checked_pairs += len(pairs_to_check)

            for (i, j), is_same in zip(pair_indices, same_pairs):
                confirmed_same[i][j] = is_same
                confirmed_same[j][i] = is_same

            # 基于确认结果重新分簇（Union-Find）
            parent = list(range(n))

            def find(x: int) -> int:
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            for i in range(n):
                for j in range(i + 1, n):
                    if confirmed_same[i][j]:
                        ri, rj = find(i), find(j)
                        if ri != rj:
                            parent[ri] = rj

            sub_clusters: Dict[int, List[Dict]] = {}
            for i in range(n):
                root = find(i)
                if root not in sub_clusters:
                    sub_clusters[root] = []
                sub_clusters[root].append(cluster[i])

            verified_clusters.extend(sub_clusters.values())

        if self.debug and ai_checked_pairs > 0:
            print(f"[去重] AI 验证了 {ai_checked_pairs} 对标题")

        return verified_clusters

    def _ai_batch_check_same_event(self, pairs: List[Tuple[str, str]]) -> List[bool]:
        """批量调用 AI 判断标题对是否描述同一事件"""
        results = []

        # 分批处理
        for batch_start in range(0, len(pairs), self.ai_batch_size):
            batch = pairs[batch_start:batch_start + self.ai_batch_size]
            batch_results = self._ai_check_batch(batch)
            results.extend(batch_results)

        return results

    def _ai_check_batch(self, pairs: List[Tuple[str, str]]) -> List[bool]:
        """调用 AI 判断一批标题对"""
        # 构建提示词
        pairs_text = ""
        for i, (a, b) in enumerate(pairs, 1):
            pairs_text += f"\n{i}. 标题A: {a}\n   标题B: {b}"

        system_prompt = (
            "你是一个新闻去重专家。判断两个新闻标题是否描述同一事件。\n"
            "规则：\n"
            "1. 同一事件的不同表述（如不同媒体的不同标题）→ 是\n"
            "2. 同一事件的不同进展/更新 → 否（它们是不同新闻）\n"
            "3. 不同但相关的事件 → 否\n"
            "4. 标题完全相同或高度相似 → 是\n\n"
            "返回严格的 JSON 数组，每个元素是 true（同一事件）或 false（不同事件）。"
        )

        user_prompt = (
            f"判断以下 {len(pairs)} 对标题是否描述同一事件：\n"
            f"{pairs_text}\n\n"
            f"返回 JSON 数组（仅包含 true/false）：\n"
            f"```json\n"
            f"[true, false, true, ...]\n"
            f"```"
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        try:
            response = self.client.chat(messages)
            return self._parse_ai_dedup_response(response, len(pairs))
        except Exception as e:
            if self.debug:
                print(f"[去重] AI 判断失败: {e}，默认全部保留")
            # AI 失败时保守处理：全部视为不同事件
            return [False] * len(pairs)

    def _parse_ai_dedup_response(self, response: str, expected_count: int) -> List[bool]:
        """解析 AI 去重判断的响应"""
        # 提取 JSON
        json_str = response.strip()
        if "```json" in json_str:
            parts = json_str.split("```json", 1)
            if len(parts) > 1:
                code_block = parts[1]
                end_idx = code_block.find("```")
                json_str = code_block[:end_idx] if end_idx != -1 else code_block
        elif "```" in json_str:
            parts = json_str.split("```", 2)
            if len(parts) >= 2:
                json_str = parts[1]

        json_str = json_str.strip()

        try:
            data = json.loads(json_str)
            if isinstance(data, list):
                results = []
                for item in data:
                    if isinstance(item, bool):
                        results.append(item)
                    elif isinstance(item, int):
                        results.append(item == 1)
                    elif isinstance(item, str):
                        results.append(item.lower() in ("true", "1", "yes"))
                    else:
                        results.append(False)
                # 补齐或截断
                while len(results) < expected_count:
                    results.append(False)
                return results[:expected_count]
        except json.JSONDecodeError:
            pass

        # 解析失败，保守处理
        if self.debug:
            print(f"[去重] AI 响应解析失败，默认全部保留")
        return [False] * expected_count

    def _merge_clusters(
        self, clusters: List[List[Dict]]
    ) -> Tuple[List[Dict], List[Dict], List[Dict]]:
        """
        从每个簇中选择最佳条目，合并其余

        选择策略：
        1. 优先保留热榜条目（信息更丰富：有排名、时间轨迹）
        2. 在同来源中，保留排名最高/信息最丰富的
        3. 合并来源信息：将其他条目的来源添加到保留条目的 merged_sources
        """
        kept_items = []
        removed_items = []
        merged_groups = []

        for cluster in clusters:
            if len(cluster) <= 1:
                kept_items.extend(cluster)
                continue

            # 选择最佳条目
            best = self._select_best_item(cluster)
            others = [item for item in cluster if item["_dedup_id"] != best["_dedup_id"]]

            # 合并来源信息
            merged_sources = []
            for other in others:
                source_name = other.get("source_name", "")
                source_type = other.get("_source_type", "")
                keyword = other.get("_keyword", "")
                merged_sources.append({
                    "source_name": source_name,
                    "source_type": source_type,
                    "keyword": keyword,
                    "title": other.get("title", ""),
                })

            if merged_sources:
                if "_merged_sources" not in best:
                    best["_merged_sources"] = []
                best["_merged_sources"].extend(merged_sources)

            kept_items.append(best)
            removed_items.extend(others)

            merged_groups.append({
                "kept_title": best.get("title", ""),
                "removed_titles": [o.get("title", "") for o in others],
                "reason": "similarity_cluster",
            })

        return kept_items, removed_items, merged_groups

    def _select_best_item(self, cluster: List[Dict]) -> Dict:
        """
        从簇中选择最佳条目

        优先级：
        1. 热榜条目 > RSS 条目（热榜有排名信息）
        2. 排名更高（数值更小）
        3. 出现次数更多
        4. 来源更多
        """
        def score_item(item: Dict) -> Tuple:
            source_type = item.get("_source_type", "rss")
            # 热榜优先
            type_priority = 0 if source_type == "hotlist" else 1

            # 排名（越小越好，取反使排序升序）
            ranks = item.get("ranks", [])
            best_rank = min(ranks) if ranks else 99
            rank_score = -best_rank

            # 出现次数
            count = item.get("count", 1)

            # 标题长度（更长的标题通常信息更丰富）
            title_len = len(item.get("title", ""))

            return (type_priority, rank_score, count, title_len)

        return max(cluster, key=score_item)

    def _rebuild_stats(
        self,
        original_stats: List[Dict],
        kept_items: List[Dict],
        source_type: str,
    ) -> List[Dict]:
        """根据去重后的条目重建 stats 结构"""
        kept_ids = {item["_dedup_id"] for item in kept_items if item.get("_source_type") == source_type}

        new_stats = []
        for stat in original_stats:
            word = stat.get("word", "")
            new_titles = []
            for title_data in stat.get("titles", []):
                # 查找对应的 dedup_id
                item_id = title_data.get("_dedup_id")
                if item_id is not None and item_id in kept_ids:
                    # 找到 kept_item，使用合并后的数据
                    kept_item = next(
                        (i for i in kept_items if i["_dedup_id"] == item_id),
                        title_data,
                    )
                    # 清理内部字段
                    clean_item = {k: v for k, v in kept_item.items() if not k.startswith("_")}
                    new_titles.append(clean_item)
                elif item_id is None:
                    # 没有 dedup_id 的条目（不应该发生），保留原样
                    new_titles.append(title_data)

            if new_titles:
                new_stats.append({
                    "word": word,
                    "count": len(new_titles),
                    "position": stat.get("position", 999),
                    "titles": new_titles,
                    "percentage": stat.get("percentage", 0),
                })

        return new_stats