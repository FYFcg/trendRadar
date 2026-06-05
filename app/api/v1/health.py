"""健康检查端点"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_session

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict:
    """轻量级存活检查"""
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "time": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/readyz")
async def readyz(db: AsyncSession = Depends(get_session)) -> dict:
    """就绪检查（验证数据库连通性）"""
    db_ok = False
    db_error: str | None = None
    try:
        result = await db.execute(text("SELECT 1"))
        db_ok = result.scalar() == 1
    except Exception as exc:  # noqa: BLE001
        db_error = str(exc)

    return {
        "status": "ok" if db_ok else "degraded",
        "checks": {
            "database": {
                "ok": db_ok,
                "error": db_error,
            }
        },
        "time": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/version")
async def version() -> dict:
    return {"version": settings.APP_VERSION, "name": settings.APP_NAME}