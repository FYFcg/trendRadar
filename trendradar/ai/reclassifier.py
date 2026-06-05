# coding=utf-8
"""
AI 语义重分类模块

对关键词分类结果进行 AI 语义校验和重分类，解决：
1. 关键词匹配不准确（如"苹果"匹配到水果而非苹果公司）
2. 同一新闻被错误归类到不相关的关键词组
3. 跨数据源相同事件被分到不同关键词组

工作流程：
1. 接收关键词分类后的 stats 数据
2. 对每个关键词组下的新闻，用 AI 判断是否真正属于该分类
3. 对误分类的新闻，用 AI 重新分配到最合适的分类
4. 返回修正后的 stats 数据

设计原则：
- 仅在 filter.method=keyword 时生效（AI 筛选模式已有自己的分类逻辑）
- 可配置化：可独立开关、可调阈值
- 增量式：只处理有疑问的分类，不重做全部分类
"""

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from trendradar.ai.client import AIClient


@dataclass
class ReclassifyResult:
    """重分类结果"""
    stats: List[Dict] = field(default_factory=list)  # 修正后的 stats
    reclassified_count: int = 0                        # 被重新分类的条目数
    removed_count: int = 0                             # 被移除的条目数（不属于任何分类）
    details: List[Dict] = field(default_factory=list)  # 重分类详情
    success: bool = False
    error: str = ""


class AIReclassifier:
    """AI 语义重分类器"""

    def __init__(
        self,
        ai_config: Dict[str, Any],
        reclassify_config: Dict[str, Any],
        get_time_func: Callable,
        debug: bool = False,
    ):
        self.ai_config = ai_config
        self.reclassify_config = reclassify_config
        self.get_time_func = get_time_func
        self.debug = debug

        # 参数
        self.confidence_threshold = reclassify_config.get("CONFIDENCE_THRESHOLD", 0.6)
        self.batch_size = reclassify_config.get("RECLASSIFY_BATCH_SIZE", 100)
        self.enabled = reclassify_config.get("ENABLED", False)

        # AI 客户端
        self.client = AIClient(ai_config)

    def reclassify(
        self,
        stats: List[Dict],
        word_groups: Optional[List[Dict]] = None,
    ) -> ReclassifyResult:
        """
        对关键词分类结果进行 AI 语义重分类

        Args:
            stats: 关键词分类后的统计结果
            word_groups: 词组配置（提供分类语义信息）

        Returns:
            ReclassifyResult: 重分类结果
        """
        result = ReclassifyResult()

        if not self.enabled:
            result.stats = stats
            result.success = True
            return result

        if not stats:
            result.stats = stats
            result.success = True
            return result

        # 验证 AI 配置
        valid, error = self.client.validate_config()
        if not valid:
            print(f"[重分类] AI 配置无效: {error}，跳过重分类")
            result.stats = stats
            result.success = True
            return result

        # 1. 构建分类标签列表（从 stats 中提取）
        categories = self._build_categories(stats, word_groups)

        if self.debug:
            print(f"[重分类] 分类标签: {len(categories)} 个")
            for c in categories:
                print(f"  {c['name']}: {c.get('description', '(无描述)')}")

        # 2. 收集所有新闻，标记原始分类
        all_news = self._collect_news(stats)

        if not all_news:
            result.stats = stats
            result.success = True
            return result

        if self.debug:
            print(f"[重分类] 待校验新闻: {len(all_news)} 条")

        # 3. 批量调用 AI 重分类
        reclassify_map = self._ai_batch_reclassify(all_news, categories)

        if not reclassify_map:
            # AI 重分类失败，保留原结果
            result.stats = stats
            result.success = True
            return result

        # 4. 应用重分类结果
        new_stats, reclassified_count, removed_count, details = self._apply_reclassify(
            stats, reclassify_map, categories
        )

        result.stats = new_stats
        result.reclassified_count = reclassified_count
        result.removed_count = removed_count
        result.details = details
        result.success = True

        if reclassified_count > 0 or removed_count > 0:
            print(f"[重分类] 完成: {reclassified_count} 条重分类, {removed_count} 条移除")

        return result

    def _build_categories(
        self,
        stats: List[Dict],
        word_groups: Optional[List[Dict]],
    ) -> List[Dict]:
        """构建分类标签列表，包含语义描述"""
        categories = []

        # 从 word_groups 获取描述信息
        wg_map = {}
        if word_groups:
            for wg in word_groups:
                key = wg.get("group_key", "")
                display_name = wg.get("display_name", key)
                normal_words = wg.get("normal", [])
                required_words = wg.get("required", [])
                # 用关键词列表作为描述
                all_words = [w.get("word", "") if isinstance(w, dict) else str(w) for w in normal_words + required_words]
                description = "、".join(all_words[:10]) if all_words else display_name
                wg_map[key] = {"display_name": display_name, "description": description}

        for stat in stats:
            word = stat.get("word", "")
            wg_info = wg_map.get(word, {})
            categories.append({
                "name": word,
                "description": wg_info.get("description", word),
            })

        return categories

    def _collect_news(self, stats: List[Dict]) -> List[Dict]:
        """收集所有新闻，标记原始分类"""
        news = []
        idx = 0
        for stat in stats:
            word = stat.get("word", "")
            for title_data in stat.get("titles", []):
                item = dict(title_data)
                item["_news_id"] = idx
                item["_original_category"] = word
                news.append(item)
                idx += 1
        return news

    def _ai_batch_reclassify(
        self,
        all_news: List[Dict],
        categories: List[Dict],
    ) -> Dict[int, Dict]:
        """
        批量调用 AI 对新闻进行重分类

        Returns:
            {news_id: {"category": str, "confidence": float, "original": str}}
        """
        # 构建分类标签文本
        cat_list = "\n".join(
            f"{i+1}. {c['name']}: {c['description']}"
            for i, c in enumerate(categories)
        )

        # 分批处理
        all_results = {}
        total_batches = (len(all_news) + self.batch_size - 1) // self.batch_size

        for batch_idx in range(total_batches):
            start = batch_idx * self.batch_size
            end = min(start + self.batch_size, len(all_news))
            batch = all_news[start:end]

            # 构建新闻列表
            news_list = "\n".join(
                f"{n['_news_id']}. [{n.get('source_name', '')}] {n.get('title', '')} (原分类: {n['_original_category']})"
                for n in batch
            )

            system_prompt = (
                "你是一个新闻分类专家。根据给定的分类标签，判断每条新闻最合适的分类。\n\n"
                "规则：\n"
                "1. 每条新闻只归入一个最相关的分类\n"
                "2. 如果新闻不属于任何分类，将 category 设为 \"__none__\"\n"
                "3. 给出 0.0-1.0 的置信度分数（1.0=完全确定，0.5=勉强相关）\n"
                "4. 严格根据新闻标题的语义判断，不要被表面关键词误导\n"
                "5. 如果原分类正确，保持原分类\n\n"
                "返回严格的 JSON 数组。"
            )

            user_prompt = (
                f"## 分类标签\n\n{cat_list}\n\n"
                f"## 新闻列表（共 {len(batch)} 条）\n\n{news_list}\n\n"
                f"请对每条新闻判断最合适的分类。返回 JSON 数组：\n"
                f"```json\n"
                f'[{{"id": 0, "category": "AI工程", "confidence": 0.9}}, ...]\n'
                f"```\n"
                f"注意：id 是新闻编号，category 是分类名称（必须与上方标签一致），confidence 是置信度。"
            )

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]

            try:
                response = self.client.chat(messages)
                batch_results = self._parse_reclassify_response(response, batch)
                all_results.update(batch_results)
            except Exception as e:
                print(f"[重分类] 批次 {batch_idx + 1} AI 调用失败: {e}")
                continue

        return all_results

    def _parse_reclassify_response(
        self,
        response: str,
        batch: List[Dict],
    ) -> Dict[int, Dict]:
        """解析 AI 重分类响应"""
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

        # 构建新闻 ID 映射
        news_map = {n["_news_id"]: n for n in batch}

        try:
            data = json.loads(json_str)
            if not isinstance(data, list):
                return {}

            results = {}
            for item in data:
                if not isinstance(item, dict):
                    continue
                news_id = item.get("id")
                if news_id not in news_map:
                    continue

                category = str(item.get("category", "")).strip()
                confidence = item.get("confidence", 0.5)
                try:
                    confidence = float(confidence)
                    confidence = max(0.0, min(1.0, confidence))
                except (ValueError, TypeError):
                    confidence = 0.5

                original = news_map[news_id]["_original_category"]
                results[news_id] = {
                    "category": category,
                    "confidence": confidence,
                    "original": original,
                }

            return results
        except json.JSONDecodeError as e:
            if self.debug:
                print(f"[重分类] JSON 解析失败: {e}")
            return {}

    def _apply_reclassify(
        self,
        original_stats: List[Dict],
        reclassify_map: Dict[int, Dict],
        categories: List[Dict],
    ) -> Tuple[List[Dict], int, int, List[Dict]]:
        """
        应用重分类结果到 stats

        Returns:
            (new_stats, reclassified_count, removed_count, details)
        """
        # 构建分类名称到 stat 的映射
        category_names = {c["name"] for c in categories}

        # 收集所有新闻及其新分类
        news_with_new_category = []
        idx = 0
        for stat in original_stats:
            word = stat.get("word", "")
            for title_data in stat.get("titles", []):
                item = dict(title_data)
                item["_news_id"] = idx
                item["_original_category"] = word

                # 查找重分类结果
                reclassify_info = reclassify_map.get(idx)
                if reclassify_info:
                    new_cat = reclassify_info["category"]
                    confidence = reclassify_info["confidence"]

                    if new_cat == "__none__" or confidence < self.confidence_threshold:
                        item["_new_category"] = "__remove__"
                    elif new_cat != word and new_cat in category_names:
                        item["_new_category"] = new_cat
                    else:
                        item["_new_category"] = word  # 保持原分类
                else:
                    item["_new_category"] = word  # 无重分类结果，保持原分类

                news_with_new_category.append(item)
                idx += 1

        # 按新分类重新分组
        new_groups: Dict[str, List[Dict]] = {}
        removed_count = 0
        reclassified_count = 0
        details = []

        for item in news_with_new_category:
            new_cat = item.get("_new_category", item["_original_category"])

            if new_cat == "__remove__":
                removed_count += 1
                details.append({
                    "title": item.get("title", ""),
                    "original": item["_original_category"],
                    "new": "__removed__",
                    "reason": "low_confidence",
                })
                continue

            if new_cat != item["_original_category"]:
                reclassified_count += 1
                details.append({
                    "title": item.get("title", ""),
                    "original": item["_original_category"],
                    "new": new_cat,
                    "reason": "reclassified",
                })

            if new_cat not in new_groups:
                new_groups[new_cat] = []
            # 清理内部字段
            clean_item = {k: v for k, v in item.items() if not k.startswith("_")}
            new_groups[new_cat].append(clean_item)

        # 重建 stats
        # 保留原始 stat 的 position 等元信息
        original_stat_map = {s.get("word", ""): s for s in original_stats}
        new_stats = []

        for cat_name, titles in new_groups.items():
            orig_stat = original_stat_map.get(cat_name, {})
            new_stats.append({
                "word": cat_name,
                "count": len(titles),
                "position": orig_stat.get("position", 999),
                "titles": titles,
                "percentage": orig_stat.get("percentage", 0),
            })

        # 按 position 排序
        new_stats.sort(key=lambda x: (x.get("position", 999), -x["count"]))

        return new_stats, reclassified_count, removed_count, details