"""通用 schema"""
from __future__ import annotations

from typing import Generic, List, TypeVar

from pydantic import BaseModel, Field


T = TypeVar("T")


class Pagination(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=200)


class Page(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    page_size: int


class OkResponse(BaseModel):
    ok: bool = True
    message: str = ""