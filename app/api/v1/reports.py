"""用户报告 API（M3）

Endpoints:
- GET  /api/v1/reports             列表（分页 + 模式过滤）
- GET  /api/v1/reports/{id}        详情（不含 html_content）
- GET  /api/v1/reports/{id}/html   报告 HTML（直接渲染）
- POST /api/v1/reports/trigger     同步触发一次流水线（filter → build report）
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, get_current_user, get_session
from app.models.user_report import UserReport
from app.schemas.common import Page
from app.schemas.delivery import DeliveryResult, ResendRequest
from app.schemas.report import (
    ReportDetail,
    ReportSummaryItem,
    TriggerRequest,
    TriggerResponse,
)
from app.services.delivery_service import deliver_report
from app.services.filter_service import run_filter_for_user, run_rss_filter_for_user
from app.services.report_service import build_user_report, get_effective_report_mode

logger = logging.getLogger(__name__)
router = APIRouter()


_VALID_MODES = {"daily", "current", "incremental"}


@router.get("", response_model=Page[ReportSummaryItem])
async def list_reports(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    mode: Optional[str] = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> Page[ReportSummaryItem]:
    base = select(UserReport).where(UserReport.user_id == user.id)
    count_q = select(func.count()).select_from(UserReport).where(UserReport.user_id == user.id)
    if mode:
        if mode not in _VALID_MODES:
            raise HTTPException(status_code=422, detail=f"非法 mode: {mode}")
        base = base.where(UserReport.mode == mode)
        count_q = count_q.where(UserReport.mode == mode)

    total = (await db.execute(count_q)).scalar_one()
    rows = (
        await db.execute(
            base.order_by(UserReport.generated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    items = [
        ReportSummaryItem(
            id=r.id,
            user_id=r.user_id,
            mode=r.mode,
            title=r.title,
            item_count=r.item_count,
            generated_at=r.generated_at,
            has_html=bool(r.html_content),
        )
        for r in rows
    ]
    return Page[ReportSummaryItem](items=items, total=total, page=page, page_size=page_size)


@router.get("/{report_id}", response_model=ReportDetail)
async def get_report(
    report_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> ReportDetail:
    r = (
        await db.execute(
            select(UserReport).where(
                UserReport.id == report_id, UserReport.user_id == user.id
            )
        )
    ).scalars().first()
    if r is None:
        raise HTTPException(status_code=404, detail="report not found")
    return ReportDetail.model_validate(r)


@router.get("/{report_id}/html", response_class=HTMLResponse)
async def get_report_html(
    report_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    r = (
        await db.execute(
            select(UserReport).where(
                UserReport.id == report_id, UserReport.user_id == user.id
            )
        )
    ).scalars().first()
    if r is None:
        raise HTTPException(status_code=404, detail="report not found")
    if not r.html_content:
        raise HTTPException(status_code=404, detail="html content unavailable")
    return HTMLResponse(content=r.html_content, status_code=200)


@router.post("/trigger", response_model=TriggerResponse, status_code=status.HTTP_201_CREATED)
async def trigger_pipeline(
    payload: TriggerRequest = TriggerRequest(),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> TriggerResponse:
    """同步触发：filter → build report，返回新报告 id。"""
    started = datetime.now(timezone.utc)

    if payload.mode is not None:
        if payload.mode not in _VALID_MODES:
            raise HTTPException(status_code=422, detail=f"非法 mode: {payload.mode}")
        mode = payload.mode
    else:
        mode = await get_effective_report_mode(db, user.id)

    try:
        summary = await run_filter_for_user(
            db, user_id=user.id, lookback_hours=payload.lookback_hours,
        )
        rss_summary = await run_rss_filter_for_user(
            db, user_id=user.id, lookback_hours=payload.lookback_hours,
        )

        # AI 跨数据源去重
        import asyncio
        from app.services.dedup_service import run_dedup
        from app.services.translation_service import run_translation
        summary, rss_summary, _ = await asyncio.to_thread(
            run_dedup, summary, rss_summary,
        )

        # AI 翻译
        summary, rss_summary = await asyncio.to_thread(
            run_translation, summary, rss_summary,
        )

        report = await build_user_report(
            db, user_id=user.id, summary=summary, mode=mode,
            rss_summary=rss_summary,
        )
    except FileNotFoundError as exc:
        logger.exception("trigger 失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"frequency_words 缺失: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("trigger 失败: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return TriggerResponse(
        report_id=report.id,
        item_count=report.item_count,
        mode=mode,
        duration_seconds=(datetime.now(timezone.utc) - started).total_seconds(),
    )


@router.post(
    "/{report_id}/resend",
    response_model=DeliveryResult,
    status_code=status.HTTP_200_OK,
)
async def resend_report(
    report_id: int,
    payload: ResendRequest = ResendRequest(),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_session),
) -> DeliveryResult:
    """重新发送一份报告到指定收件人（或偏好里配置的收件人）。"""
    r = (
        await db.execute(
            select(UserReport).where(
                UserReport.id == report_id, UserReport.user_id == user.id
            )
        )
    ).scalars().first()
    if r is None:
        raise HTTPException(status_code=404, detail="report not found")

    summary = await deliver_report(
        db, report=r, recipients=payload.emails,
    )
    return DeliveryResult(
        report_id=summary.report_id,
        attempted=summary.attempted,
        succeeded=summary.succeeded,
        failed=summary.failed,
        skipped=summary.skipped,
        log_ids=summary.log_ids,
        detail=summary.detail,
    )