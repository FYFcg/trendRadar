"""仪表盘 schemas（M5）"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict


class DashboardStats(BaseModel):
    """顶部 4 个指标卡。"""

    reports_today: int = 0
    reports_total: int = 0
    deliveries_today: int = 0
    delivery_success_rate: float = 0.0
    matched_today: int = 0
    monitored_emails: int = 0


class RecentReportItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mode: str
    title: str
    item_count: int
    generated_at: datetime


class RecentDeliveryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    report_id: Optional[int]
    target: str
    status: str
    error: Optional[str]
    sent_at: datetime


class HotTitleItem(BaseModel):
    """Top 命中标题（按近 24 小时聚合）"""

    title: str
    platform_name: str
    rank: int
    url: str
    fetched_at: datetime


class TrendBucket(BaseModel):
    """近 N 天的趋桶。"""

    date: str  # YYYY-MM-DD
    reports: int
    deliveries: int
    matched: int


class DashboardOut(BaseModel):
    stats: DashboardStats
    recent_reports: List[RecentReportItem]
    recent_deliveries: List[RecentDeliveryItem]
    hot_titles: List[HotTitleItem]
    trend: List[TrendBucket]
    server_time: datetime