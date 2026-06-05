"""推送相关 Pydantic schemas（M4）"""
from __future__ import annotations

from datetime import datetime
from typing import Optional, List

from pydantic import BaseModel, ConfigDict, Field


class DeliveryLogItem(BaseModel):
    """单条推送日志"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    report_id: Optional[int] = None
    channel: str
    target: str
    status: str = Field(description="pending / success / failed / skipped")
    error: Optional[str] = None
    sent_at: datetime


class DeliveryLogPage(BaseModel):
    """分页推送日志"""

    items: List[DeliveryLogItem]
    total: int
    page: int
    page_size: int


class DeliveryResult(BaseModel):
    """单次推送动作的同步返回值"""

    report_id: int
    attempted: int
    succeeded: int
    failed: int
    skipped: int
    log_ids: List[int] = Field(default_factory=list)
    detail: Optional[str] = None


class ResendRequest(BaseModel):
    """重发邮件请求体"""

    emails: Optional[List[str]] = Field(
        default=None,
        description="覆盖偏好里的收件人。为空则使用 user_preferences.delivery_emails",
    )