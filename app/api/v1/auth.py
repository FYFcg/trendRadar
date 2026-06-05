"""认证端点（M6）

- POST /auth/register：注册（bcrypt 哈希）
- POST /auth/login   ：返回 JWT
- POST /auth/logout  ：占位（JWT 无服务端状态，由前端清除 token 即可）

向后兼容：
- 仍保留 MOCK_USER 回退路径（在 get_current_user 中）；新注册用户使用真实认证
"""
from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_session
from app.core.exceptions import ConflictError, Unauthorized
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.user import LoginRequest, TokenResponse, UserCreate, UserOut
from app.services import preference_service

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(
    payload: UserCreate,
    db: AsyncSession = Depends(get_session),
) -> UserOut:
    """注册新用户。

    - 邮箱重复 → 409
    - 自动创建默认偏好（与 demo 用户同款）
    """
    existing = (
        await db.execute(select(User).where(User.email == str(payload.email)))
    ).scalars().first()
    if existing is not None:
        raise ConflictError("邮箱已注册")

    user = User(
        email=str(payload.email),
        password_hash=hash_password(payload.password),
        display_name=payload.display_name or str(payload.email).split("@", 1)[0],
        is_active=True,
        is_superuser=False,
    )
    db.add(user)
    await db.flush()
    # 初始化用户偏好
    await preference_service.get_or_create_preference(
        db, user.id, default_email=str(payload.email)
    )
    await db.commit()
    await db.refresh(user)
    logger.info("user registered id=%s email=%s", user.id, user.email)
    return UserOut.model_validate(user)


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_session),
) -> TokenResponse:
    """密码登录，返回 JWT。"""
    user = (
        await db.execute(select(User).where(User.email == str(payload.email)))
    ).scalars().first()
    if user is None or not user.password_hash:
        raise Unauthorized("邮箱或密码错误")
    if not verify_password(payload.password, user.password_hash):
        raise Unauthorized("邮箱或密码错误")
    if not user.is_active:
        raise Unauthorized("用户已禁用")

    expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(
        subject=user.id,
        expires_delta=expires,
        extra_claims={"email": user.email},
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=int(expires.total_seconds()),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout():
    """JWT 无服务端状态：前端清除 token 即可。

    若后续加 token 黑名单/旋转，可在此端点写入 Redis。
    """
    from fastapi.responses import Response
    return Response(status_code=204)