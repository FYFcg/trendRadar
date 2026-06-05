"""用户偏好领域服务"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.user_preference import UserPreference
from app.schemas.preference import PreferenceUpdate


async def get_preference(db: AsyncSession, user_id: int) -> Optional[UserPreference]:
    result = await db.execute(
        select(UserPreference).where(UserPreference.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def get_or_create_preference(
    db: AsyncSession, user_id: int, default_email: str = ""
) -> UserPreference:
    """获取偏好，不存在则创建默认值"""
    pref = await get_preference(db, user_id)
    if pref is not None:
        return pref

    pref = UserPreference(
        user_id=user_id,
        report_mode=settings.DEFAULT_REPORT_MODE,
        ai_translation_enabled=settings.DEFAULT_AI_TRANSLATION,
        target_language=settings.DEFAULT_TARGET_LANGUAGE,
        delivery_emails=[default_email] if default_email else [],
        delivery_cron=settings.DEFAULT_DELIVERY_CRON,
        window_start="09:00",
        window_end="21:00",
    )
    db.add(pref)
    await db.commit()
    await db.refresh(pref)
    return pref


async def update_preference(
    db: AsyncSession, user_id: int, payload: PreferenceUpdate
) -> UserPreference:
    """更新偏好（不存在则先创建）"""
    pref = await get_preference(db, user_id)

    if pref is None:
        pref = UserPreference(user_id=user_id)
        db.add(pref)

    # delivery_emails 是 List[EmailStr]，存库需序列化为 str
    pref.report_mode = payload.report_mode
    pref.ai_translation_enabled = payload.ai_translation_enabled
    pref.target_language = payload.target_language
    pref.delivery_emails = [str(e) for e in payload.delivery_emails]
    pref.delivery_cron = payload.delivery_cron
    pref.window_start = payload.window_start
    pref.window_end = payload.window_end

    await db.commit()
    await db.refresh(pref)
    return pref