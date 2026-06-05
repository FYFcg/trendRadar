"""跨方言类型适配

在 PostgreSQL 上使用 JSONB（更高效、支持索引），
在 SQLite 上回退到 JSON（仅开发用）。
"""
from __future__ import annotations

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import TypeDecorator


class JSONType(TypeDecorator):
    """跨方言 JSON 类型"""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())


def get_default_json() -> dict:
    return {}


def get_default_list() -> list:
    return []