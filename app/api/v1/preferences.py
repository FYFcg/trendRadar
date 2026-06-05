"""用户偏好端点（前端配置中心唯一持久化对象）"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_current_user, get_session
from app.schemas.preference import PreferenceOut, PreferenceUpdate
from app.services import preference_service


router = APIRouter()


@router.get("", response_model=PreferenceOut)
async def get_my_preference(
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> PreferenceOut:
    """获取当前用户的偏好（不存在则用默认值创建）"""
    pref = await preference_service.get_or_create_preference(
        db, current.id, default_email=current.email
    )
    return PreferenceOut.model_validate(pref)


@router.put("", response_model=PreferenceOut)
async def update_my_preference(
    payload: PreferenceUpdate,
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> PreferenceOut:
    """更新当前用户的偏好"""
    pref = await preference_service.update_preference(db, current.id, payload)
    return PreferenceOut.model_validate(pref)