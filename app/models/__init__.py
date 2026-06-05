"""SQLAlchemy ORM 模型

汇总导入：保证 Alembic autogenerate 能扫描到所有模型。
"""
from app.db.base import Base
from app.models.user import User
from app.models.user_preference import UserPreference
from app.models.shared_news import SharedNewsSnapshot, SharedNewsTitle
from app.models.shared_rss import SharedRSSFeed, SharedRSSItem
from app.models.user_report import UserReport
from app.models.delivery_log import DeliveryLog

__all__ = [
    "Base",
    "User",
    "UserPreference",
    "SharedNewsSnapshot",
    "SharedNewsTitle",
    "SharedRSSFeed",
    "SharedRSSItem",
    "UserReport",
    "DeliveryLog",
]