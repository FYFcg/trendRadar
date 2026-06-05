"""用户偏好 schema（前端配置中心）"""
from __future__ import annotations

import re
from datetime import datetime
from typing import List, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


CRON_RE = re.compile(r"^[\s\S]+$")  # 简单兜底，详细校验在 M2 用 croniter
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

ReportMode = Literal["daily", "current", "incremental"]


class PreferenceBase(BaseModel):
    report_mode: ReportMode = "daily"
    ai_translation_enabled: bool = False
    target_language: str = "zh-CN"
    delivery_emails: List[EmailStr] = Field(default_factory=list, max_length=5)
    delivery_cron: str = "0 9 * * *"
    window_start: str = "09:00"
    window_end: str = "21:00"

    @field_validator("delivery_cron")
    @classmethod
    def _validate_cron(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("cron 表达式不能为空")
        # 5 段 cron（M2 引入 croniter 后做严格解析）
        parts = v.split()
        if len(parts) != 5:
            raise ValueError("cron 表达式必须为 5 段（分 时 日 月 周）")
        return v

    @field_validator("window_start", "window_end")
    @classmethod
    def _validate_time(cls, v: str) -> str:
        if not TIME_RE.match(v):
            raise ValueError("时间格式必须为 HH:MM (00:00-23:59)")
        return v

    @field_validator("target_language")
    @classmethod
    def _validate_lang(cls, v: str) -> str:
        if not v or len(v) > 16:
            raise ValueError("language 不合法")
        return v


class PreferenceUpdate(PreferenceBase):
    """更新偏好（前端 PUT 请求体）"""
    pass


class PreferenceOut(PreferenceBase):
    user_id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)