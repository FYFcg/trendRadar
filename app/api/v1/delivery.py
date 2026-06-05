"""推送日志 API（M4）

Endpoints:
- GET  /api/v1/delivery/logs                        当前用户的推送历史（分页）
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_current_user, get_session
from app.models.delivery_log import DeliveryLog
from app.schemas.delivery import DeliveryLogItem, DeliveryLogPage

router = APIRouter()

_VALID_STATUSES = {"pending", "success", "failed", "skipped"}


@router.get("/logs", response_model=DeliveryLogPage)
async def list_delivery_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    report_id: Optional[int] = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> DeliveryLogPage:
    base = select(DeliveryLog).where(DeliveryLog.user_id == user.id)
    count_q = (
        select(func.count())
        .select_from(DeliveryLog)
        .where(DeliveryLog.user_id == user.id)
    )

    if status_filter:
        if status_filter not in _VALID_STATUSES:
            raise HTTPException(status_code=422, detail=f"非法 status: {status_filter}")
        base = base.where(DeliveryLog.status == status_filter)
        count_q = count_q.where(DeliveryLog.status == status_filter)

    if report_id is not None:
        base = base.where(DeliveryLog.report_id == report_id)
        count_q = count_q.where(DeliveryLog.report_id == report_id)

    total = (await db.execute(count_q)).scalar_one()
    rows = (
        await db.execute(
            base.order_by(DeliveryLog.sent_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    items = [DeliveryLogItem.model_validate(r) for r in rows]
    return DeliveryLogPage(
        items=items, total=total, page=page, page_size=page_size,
    )