"""API v1 路由聚合"""
from fastapi import APIRouter

from app.api.v1 import auth, dashboard, delivery, health, preferences, reports, system, users

api_router = APIRouter(prefix="/api/v1")

# 健康检查
api_router.include_router(health.router, tags=["health"])

# M1：用户与偏好
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(preferences.router, prefix="/preferences", tags=["preferences"])

# M2：系统/调试（手动触发爬取） + 平台/RSS 只读（M5）
api_router.include_router(system.router, prefix="/system", tags=["system"])

# M3：用户报告
api_router.include_router(reports.router, prefix="/reports", tags=["reports"])

# M4：推送日志
api_router.include_router(delivery.router, prefix="/delivery", tags=["delivery"])

# M5：仪表盘
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"])