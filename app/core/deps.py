"""FastAPI 依赖项

M6 起：支持真实 JWT 认证。

策略：
- 若请求带合法 Authorization: Bearer <jwt> → 解码 sub 作为 user_id
- 若 settings.AUTH_REQUIRED=False（默认）且无 token → 回退 mock 用户（开发态）
- 若 AUTH_REQUIRED=True 且无/非法 token → 401
"""
from __future__ import annotations

from typing import AsyncGenerator, Optional

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import Unauthorized
from app.core.security import decode_access_token
from app.db.session import get_db


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async for s in get_db():
        yield s


class CurrentUser:
    """当前用户上下文。

    属性：
      id: 数据库用户主键
      email: 用户邮箱
    """

    def __init__(self, id: int, email: str):
        self.id = id
        self.email = email


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip() or None
    return None


async def get_current_user(
    authorization: Optional[str] = Header(default=None),
) -> CurrentUser:
    """解析 Authorization → CurrentUser。

    - 带合法 JWT → 取 sub/email
    - 无 token 且 AUTH_REQUIRED=False → mock 用户（保留 demo 体验）
    - 其他 → 401
    """
    token = _extract_bearer(authorization)

    if token:
        payload = decode_access_token(token)
        if payload is None:
            raise Unauthorized("无效或过期的 token")
        sub = payload.get("sub")
        email = payload.get("email") or ""
        if sub is None:
            raise Unauthorized("token 缺少 sub 字段")
        try:
            uid = int(sub)
        except (TypeError, ValueError) as exc:  # pragma: no cover
            raise Unauthorized("token sub 非法") from exc
        return CurrentUser(id=uid, email=email)

    # 无 token：根据 AUTH_REQUIRED 决定
    if getattr(settings, "AUTH_REQUIRED", False):
        raise Unauthorized("缺少 Authorization 头")

    return CurrentUser(id=settings.MOCK_USER_ID, email=settings.MOCK_USER_EMAIL)