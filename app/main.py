"""FastAPI 应用入口"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.core.config import settings


logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("trendradar.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理

    启动时：
      - 确保 mock 用户存在（认证未实现期间）
      - 数据库不可用时仅记录警告，不阻塞 API（healthz 仍可用于探活）
    """
    logger.info("🚀 TrendRadar API 启动 — version=%s", settings.APP_VERSION)

    try:
        from app.db.session import get_session_factory
        from app.services.user_service import ensure_mock_user

        factory = get_session_factory()
        async with factory() as session:
            user = await ensure_mock_user(session)
            logger.info("✅ Mock 用户��绪: id=%s email=%s", user.id, user.email)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "⚠️ 启动时初始化 mock 用户失败（数据库可能未连接）：%s", exc
        )

    yield

    # 关闭：释放连接池
    try:
        from app.db.session import dispose_engine
        await dispose_engine()
    except Exception:  # noqa: BLE001
        pass

    logger.info("👋 TrendRadar API 关闭")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="多用户智能舆情监控与热点筛选平台",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 路由
    app.include_router(api_router)

    @app.get("/", include_in_schema=False)
    async def root() -> JSONResponse:
        return JSONResponse(
            {
                "name": settings.APP_NAME,
                "version": settings.APP_VERSION,
                "docs": "/api/docs",
            }
        )

    return app


app = create_app()