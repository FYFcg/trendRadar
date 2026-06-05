"""全局共享的热榜爬取数据（所有用户共用）"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, TYPE_CHECKING

from sqlalchemy import (
    String, Integer, DateTime, ForeignKey, Index, UniqueConstraint, Text, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import JSONType

if TYPE_CHECKING:
    pass


class SharedNewsSnapshot(Base):
    """一次爬取的快照（按平台维度）"""

    __tablename__ = "shared_news_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    platform_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    platform_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, server_default=func.now()
    )
    title_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    raw_payload: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)

    titles: Mapped[List["SharedNewsTitle"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_shared_news_snapshots_platform_time", "platform_id", "fetched_at"),
    )


class SharedNewsTitle(Base):
    """快照中的单条标题"""

    __tablename__ = "shared_news_titles"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("shared_news_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    platform_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    title_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    extra: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)

    snapshot: Mapped["SharedNewsSnapshot"] = relationship(back_populates="titles")

    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "title_hash",
            name="uq_shared_news_titles_snapshot_hash",
        ),
        Index("ix_shared_news_titles_platform_time", "platform_id", "fetched_at"),
    )