"""全局共享 RSS 源与文章"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, TYPE_CHECKING

from sqlalchemy import (
    String, Integer, DateTime, ForeignKey, Index, UniqueConstraint, Text, Boolean, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship


from app.db.base import Base
from app.db.types import JSONType


class SharedRSSFeed(Base):
    """RSS 源（全局，admin 维护）"""

    __tablename__ = "shared_rss_feeds"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    url: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    items: Mapped[List["SharedRSSItem"]] = relationship(
        back_populates="feed", cascade="all, delete-orphan"
    )


class SharedRSSItem(Base):
    """RSS 文章（去重以 feed_id + guid 为单位）"""

    __tablename__ = "shared_rss_items"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    feed_id: Mapped[int] = mapped_column(
        ForeignKey("shared_rss_feeds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    guid: Mapped[str] = mapped_column(String(512), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    link: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    extra: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)

    feed: Mapped["SharedRSSFeed"] = relationship(back_populates="items")

    __table_args__ = (
        UniqueConstraint("feed_id", "guid", name="uq_shared_rss_items_feed_guid"),
        Index("ix_shared_rss_items_feed_published", "feed_id", "published_at"),
    )