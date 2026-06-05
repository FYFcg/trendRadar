"""用户偏好（前端配置中心唯一持久化对象）"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List

from sqlalchemy import (
    String, Boolean, Integer, DateTime, ForeignKey, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import JSONType

if TYPE_CHECKING:
    from app.models.user import User


class UserPreference(Base):
    """用户偏好

    仅承载前端配置中心暴露的 4 项可配置内容。
    其他配置（爬取目标、关键词、AI 模型）由开发人员维护。
    """

    __tablename__ = "user_preferences"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # ① 报告模式：daily / current / incremental
    report_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="daily")

    # ② AI 翻译
    ai_translation_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    target_language: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")

    # ③ 推送邮箱（最多 5 个，存为 JSON 数组）
    delivery_emails: Mapped[List[str]] = mapped_column(
        JSONType, nullable=False, default=list
    )

    # ④ 推送频率与时间段
    delivery_cron: Mapped[str] = mapped_column(String(64), nullable=False, default="0 9 * * *")
    window_start: Mapped[str] = mapped_column(String(8), nullable=False, default="09:00")
    window_end: Mapped[str] = mapped_column(String(8), nullable=False, default="21:00")

    # 时间戳
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(back_populates="preference")