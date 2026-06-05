"""用户信息端点"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_current_user, get_session
from app.core.exceptions import ResourceNotFound
from app.schemas.user import UserMe
from app.services import user_service


router = APIRouter()


@router.get("/me", response_model=UserMe)
async def get_me(
    current: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> UserMe:
    """获取当前用户信息"""
    user = await user_service.get_user_by_id(db, current.id)
    if user is None:
        raise ResourceNotFound("当前用户不存在，请先初始化数据库")
    return UserMe.model_validate(user)