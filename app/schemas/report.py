"""Report schemas"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ReportSummaryItem(BaseModel):
    """报告列表行项（不含 html_content，避免列表过大）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    mode: str
    title: str
    item_count: int
    generated_at: datetime
    has_html: bool = True


class ReportDetail(BaseModel):
    """报告详情（含 summary，但不含 html_content）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    mode: str
    title: str
    item_count: int
    generated_at: datetime
    summary: Optional[dict[str, Any]] = None
    extra: Optional[dict[str, Any]] = None
    html_path: Optional[str] = None


class TriggerRequest(BaseModel):
    """手动触发流水线请求。"""

    mode: Optional[str] = Field(
        default=None,
        description="覆盖报告模式（daily/current/incremental），不传则用偏好",
    )
    lookback_hours: int = Field(default=24, ge=1, le=24 * 30)


class TriggerResponse(BaseModel):
    report_id: int
    item_count: int
    mode: str
    duration_seconds: float