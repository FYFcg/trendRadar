"""用户与偏好的领域服务"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.models.user import User
from app.models.user_preference import UserPreference


async def get_user_by_id(db: AsyncSession, user_id: int) -> Optional[User]:
    return await db.get(User, user_id)


async def get_user_by_email(db: AsyncSession, email: str) -> Optional[User]:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def create_user(
    db: AsyncSession,
    *,
    email: str,
    password: str = "",
    display_name: str = "",
    is_superuser: bool = False,
    user_id: Optional[int] = None,
) -> User:
    """创建用户

    `password` 为空时存空哈希（M6 阶段才需要真实密码）。
    `user_id` 仅用于创建 mock 默认用户时强制指定 id。
    """
    user = User(
        email=email,
        display_name=display_name or email.split("@")[0],
        password_hash=hash_password(password) if password else "",
        is_superuser=is_superuser,
    )
    if user_id is not None:
        user.id = user_id

    db.add(user)
    await db.flush()  # 保证 user.id 可用

    # 同步创建默认偏好
    pref = UserPreference(
        user_id=user.id,
        report_mode=settings.DEFAULT_REPORT_MODE,
        ai_translation_enabled=settings.DEFAULT_AI_TRANSLATION,
        target_language=settings.DEFAULT_TARGET_LANGUAGE,
        delivery_emails=[email] if email else [],
        delivery_cron=settings.DEFAULT_DELIVERY_CRON,
        window_start="09:00",
        window_end="21:00",
    )
    db.add(pref)
    await db.commit()
    await db.refresh(user)
    return user


async def ensure_mock_user(db: AsyncSession) -> User:
    """启动时确保 mock 用户存在（认证未实现期间）"""
    user = await get_user_by_id(db, settings.MOCK_USER_ID)
    if user is not None:
        return user

    # 检查 email 是否已被占用
    by_email = await get_user_by_email(db, settings.MOCK_USER_EMAIL)
    if by_email is not None:
        return by_email

    return await create_user(
        db,
        email=settings.MOCK_USER_EMAIL,
        password="",
        display_name="Demo User",
        is_superuser=True,
        user_id=settings.MOCK_USER_ID,
    )