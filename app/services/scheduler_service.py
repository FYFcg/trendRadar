"""自适应调度引擎

根据情报源的活跃度动态调整爬取频率：
- 活跃源（频繁更新的热榜）：每 15 分钟爬取一次
- 低频源（更新较慢的 RSS 博客/论文）：每 1 小时爬取一次
- 自适应：根据最近 N 次爬取的新增条目数，动态升降级

调度策略：
1. 初始分类：热榜平台默认 active（15min），RSS 源根据 max_age_days 判断
2. 自适应升降级：
   - 连续 3 次爬取无新内容 → 降级（active → low_freq）
   - 连续 2 次爬取有新内容 → 升级（low_freq → active）
3. 调度状态持久化到 Redis，worker 重启后恢复
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class SourceTier(Enum):
    """情报源调度层级"""
    ACTIVE = "active"         # 活跃源：15 分钟
    LOW_FREQ = "low_freq"     # 低频源：1 小时
    DISABLED = "disabled"     # 禁用源：不爬取


def _load_scheduler_config() -> dict:
    """从 app.core.config 加载调度引擎配置，失败时使用默认值。"""
    try:
        from app.core.config import settings
        return {
            "active_interval": settings.SCHEDULER_ACTIVE_INTERVAL_MINUTES,
            "low_freq_interval": settings.SCHEDULER_LOW_FREQ_INTERVAL_MINUTES,
            "consecutive_empty_to_demote": settings.SCHEDULER_CONSECUTIVE_EMPTY_TO_DEMOTE,
            "consecutive_nonempty_to_promote": settings.SCHEDULER_CONSECUTIVE_NONEMPTY_TO_PROMOTE,
        }
    except Exception:
        return {
            "active_interval": 15,
            "low_freq_interval": 60,
            "consecutive_empty_to_demote": 3,
            "consecutive_nonempty_to_promote": 2,
        }


# 层级对应的爬取间隔（分钟）—— 由 _load_scheduler_config 动态决定
_DEFAULT_CONFIG = _load_scheduler_config()
TIER_INTERVAL_MINUTES = {
    SourceTier.ACTIVE: _DEFAULT_CONFIG["active_interval"],
    SourceTier.LOW_FREQ: _DEFAULT_CONFIG["low_freq_interval"],
    SourceTier.DISABLED: 0,
}

# 自适应升降级阈值
CONSECUTIVE_EMPTY_TO_DEMOTE = _DEFAULT_CONFIG["consecutive_empty_to_demote"]
CONSECUTIVE_NONEMPTY_TO_PROMOTE = _DEFAULT_CONFIG["consecutive_nonempty_to_promote"]


@dataclass
class SourceScheduleState:
    """单个情报源的调度状态"""
    source_id: str
    source_type: str              # "platform" 或 "rss"
    tier: SourceTier = SourceTier.ACTIVE
    last_crawled_at: Optional[datetime] = None
    last_new_count: int = 0       # 最近一次爬取的新增条目数
    consecutive_empty: int = 0    # 连续无新内容的次数
    consecutive_nonempty: int = 0  # 连续有新内容的次数
    total_crawls: int = 0
    total_new_items: int = 0

    def to_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "source_type": self.source_type,
            "tier": self.tier.value,
            "last_crawled_at": self.last_crawled_at.isoformat() if self.last_crawled_at else None,
            "last_new_count": self.last_new_count,
            "consecutive_empty": self.consecutive_empty,
            "consecutive_nonempty": self.consecutive_nonempty,
            "total_crawls": self.total_crawls,
            "total_new_items": self.total_new_items,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SourceScheduleState":
        tier = SourceTier(data.get("tier", "active"))
        last_crawled = None
        if data.get("last_crawled_at"):
            try:
                last_crawled = datetime.fromisoformat(data["last_crawled_at"])
            except (ValueError, TypeError):
                pass
        return cls(
            source_id=data.get("source_id", ""),
            source_type=data.get("source_type", "platform"),
            tier=tier,
            last_crawled_at=last_crawled,
            last_new_count=data.get("last_new_count", 0),
            consecutive_empty=data.get("consecutive_empty", 0),
            consecutive_nonempty=data.get("consecutive_nonempty", 0),
            total_crawls=data.get("total_crawls", 0),
            total_new_items=data.get("total_new_items", 0),
        )


@dataclass
class CrawlDecision:
    """调度决策：哪些源需要爬取"""
    active_sources: List[str] = field(default_factory=list)    # 需要爬取的活跃源
    low_freq_sources: List[str] = field(default_factory=list)  # 需要爬取的低频源
    skipped_sources: List[str] = field(default_factory=list)   # 跳过的源（间隔未到）
    promoted: List[str] = field(default_factory=list)          # 本轮升级的源
    demoted: List[str] = field(default_factory=list)           # 本轮降级的源


class AdaptiveScheduler:
    """自适应调度引擎"""

    REDIS_KEY = "trendradar:scheduler:states"

    def __init__(self, redis_pool=None):
        """
        Args:
            redis_pool: ARQ Redis 连接池，用于持久化调度状态。
                        为 None 时使用内存字典（测试/开发用）。
        """
        self.redis_pool = redis_pool
        self._memory_states: Dict[str, SourceScheduleState] = {}

    # ---- 状态持久化 ----

    async def _load_states(self) -> Dict[str, SourceScheduleState]:
        """从 Redis 加载所有源的调度状态"""
        if self.redis_pool is None:
            return dict(self._memory_states)

        try:
            raw = await self.redis_pool.get(self.REDIS_KEY)
            if raw:
                data = json.loads(raw)
                return {k: SourceScheduleState.from_dict(v) for k, v in data.items()}
        except Exception as exc:
            logger.warning("加载调度状态失败: %s", exc)
        return {}

    async def _save_states(self, states: Dict[str, SourceScheduleState]) -> None:
        """持久化调度状态到 Redis"""
        if self.redis_pool is None:
            self._memory_states = dict(states)
            return

        try:
            data = {k: v.to_dict() for k, v in states.items()}
            await self.redis_pool.set(self.REDIS_KEY, json.dumps(data, ensure_ascii=False))
        except Exception as exc:
            logger.warning("保存调度状态失败: %s", exc)

    # ---- 初始化源 ----

    @staticmethod
    def classify_initial_tier(source_type: str, source_config: dict) -> SourceTier:
        """根据源类型和配置，判断初始调度层级。

        规则：
        - 热榜平台（platform）：默认 ACTIVE（15min）
        - RSS 源：根据 max_age_days 判断
          - max_age_days <= 1：ACTIVE（论文、新闻等每日更新源）
          - max_age_days > 1：LOW_FREQ（厂商博客等慢更新源）
        - enabled=false：DISABLED
        """
        if not source_config.get("enabled", True):
            return SourceTier.DISABLED

        if source_type == "platform":
            return SourceTier.ACTIVE

        # RSS 源
        max_age = source_config.get("max_age_days")
        if max_age is not None and int(max_age) > 1:
            return SourceTier.LOW_FREQ

        # 默认 RSS 源视为活跃（如 arXiv、Hacker News RSS 等）
        return SourceTier.ACTIVE

    async def ensure_sources_registered(
        self,
        platforms: List[dict],
        rss_feeds: List[dict],
    ) -> Dict[str, SourceScheduleState]:
        """确保所有源都已注册调度状态，新源使用初始层级。"""
        states = await self._load_states()

        for p in platforms:
            sid = f"platform:{p['id']}"
            if sid not in states:
                tier = self.classify_initial_tier("platform", p)
                states[sid] = SourceScheduleState(
                    source_id=p["id"],
                    source_type="platform",
                    tier=tier,
                )

        for f in rss_feeds:
            sid = f"rss:{f['id']}"
            if sid not in states:
                tier = self.classify_initial_tier("rss", f)
                states[sid] = SourceScheduleState(
                    source_id=f["id"],
                    source_type="rss",
                    tier=tier,
                )

        await self._save_states(states)
        return states

    # ---- 调度决策 ----

    async def decide(
        self,
        platforms: List[dict],
        rss_feeds: List[dict],
    ) -> CrawlDecision:
        """计算当前时刻需要爬取的源列表。

        Returns:
            CrawlDecision 包含各层级需要爬取的源 ID 列表
        """
        states = await self.ensure_sources_registered(platforms, rss_feeds)
        now = datetime.now(timezone.utc)
        decision = CrawlDecision()

        for sid, state in states.items():
            if state.tier == SourceTier.DISABLED:
                continue

            interval = TIER_INTERVAL_MINUTES[state.tier]
            if interval == 0:
                continue

            # 判断是否到达爬取时间
            if state.last_crawled_at is not None:
                elapsed = (now - state.last_crawled_at).total_seconds() / 60
                if elapsed < interval:
                    decision.skipped_sources.append(state.source_id)
                    continue

            if state.tier == SourceTier.ACTIVE:
                decision.active_sources.append(state.source_id)
            elif state.tier == SourceTier.LOW_FREQ:
                decision.low_freq_sources.append(state.source_id)

        return decision

    # ---- 自适应反馈 ----

    async def record_crawl_result(
        self,
        source_id: str,
        source_type: str,
        new_count: int,
    ) -> Optional[SourceTier]:
        """记录一次爬取结果，并根据自适应规则调整层级。

        Args:
            source_id: 源 ID
            source_type: "platform" 或 "rss"
            new_count: 本次爬取新增的条目数

        Returns:
            如果层级发生变化，返回新层级；否则返回 None
        """
        states = await self._load_states()
        sid = f"{source_type}:{source_id}"
        state = states.get(sid)

        if state is None:
            # 新源，创建状态
            state = SourceScheduleState(
                source_id=source_id,
                source_type=source_type,
                tier=SourceTier.ACTIVE,
            )
            states[sid] = state

        state.last_crawled_at = datetime.now(timezone.utc)
        state.last_new_count = new_count
        state.total_crawls += 1
        state.total_new_items += new_count

        old_tier = state.tier

        if new_count > 0:
            state.consecutive_empty = 0
            state.consecutive_nonempty += 1
        else:
            state.consecutive_empty += 1
            state.consecutive_nonempty = 0

        # 自适应升降级
        if state.tier == SourceTier.ACTIVE:
            if state.consecutive_empty >= CONSECUTIVE_EMPTY_TO_DEMOTE:
                state.tier = SourceTier.LOW_FREQ
                state.consecutive_empty = 0
                state.consecutive_nonempty = 0
                logger.info(
                    "自适应降级: %s → LOW_FREQ（连续 %d 次无新内容）",
                    source_id, CONSECUTIVE_EMPTY_TO_DEMOTE,
                )
        elif state.tier == SourceTier.LOW_FREQ:
            if state.consecutive_nonempty >= CONSECUTIVE_NONEMPTY_TO_PROMOTE:
                state.tier = SourceTier.ACTIVE
                state.consecutive_empty = 0
                state.consecutive_nonempty = 0
                logger.info(
                    "自适应升级: %s → ACTIVE（连续 %d 次有新内容）",
                    source_id, CONSECUTIVE_NONEMPTY_TO_PROMOTE,
                )

        await self._save_states(states)

        if state.tier != old_tier:
            return state.tier
        return None

    # ---- 查询 ----

    async def get_all_states(self) -> Dict[str, SourceScheduleState]:
        """获取所有源的调度状态"""
        return await self._load_states()

    async def get_source_state(self, source_id: str, source_type: str) -> Optional[SourceScheduleState]:
        """获取单个源的调度状态"""
        states = await self._load_states()
        return states.get(f"{source_type}:{source_id}")

    async def force_tier(self, source_id: str, source_type: str, tier: SourceTier) -> None:
        """强制设置源的调度层级（管理操作）"""
        states = await self._load_states()
        sid = f"{source_type}:{source_id}"
        state = states.get(sid)
        if state:
            state.tier = tier
            state.consecutive_empty = 0
            state.consecutive_nonempty = 0
            await self._save_states(states)