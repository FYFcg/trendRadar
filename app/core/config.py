"""开发者级配置：环境变量 + .env 加载

所有用户级配置存储在数据库 user_preferences 表中，由前端配置中心维护。
本文件仅承载开发/部署时确定的配置项。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """应用设置（开发者层）"""

    # --- App ---
    APP_NAME: str = "TrendRadar"
    APP_VERSION: str = "2.0.0"
    DEBUG: bool = False
    TIMEZONE: str = "Asia/Shanghai"

    # --- Database ---
    DATABASE_URL: str = (
        "postgresql+asyncpg://trendradar:trendradar@localhost:5432/trendradar"
    )
    DATABASE_ECHO: bool = False

    # --- Redis / ARQ ---
    REDIS_URL: str = "redis://localhost:6379/0"

    # --- Security（认证暂不实现，但变量预留） ---
    SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24

    # --- CORS ---
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
    ]

    # --- SMTP（mailhog 占位） ---
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 1025
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = False
    SMTP_FROM: str = "trendradar@local.dev"

    # --- AI（默认 DeepSeek） ---
    AI_MODEL: str = "deepseek/deepseek-chat"
    AI_API_KEY: str = ""
    AI_BASE_URL: str = "https://api.deepseek.com/v1"
    AI_TIMEOUT_SECONDS: int = 60

    # --- AI 去重 ---
    AI_DEDUP_ENABLED: bool = True
    AI_DEDUP_SIMILARITY_THRESHOLD: float = 0.75
    AI_DEDUP_SEMANTIC_ENABLED: bool = True
    AI_DEDUP_SEMANTIC_THRESHOLD: float = 0.85
    AI_DEDUP_SEMANTIC_BATCH_SIZE: int = 50

    # --- AI 翻译 ---
    AI_TRANSLATION_ENABLED: bool = True
    AI_TRANSLATION_LANGUAGE: str = "中文"
    AI_TRANSLATION_PROMPT_FILE: str = "ai_translation_prompt.txt"

    # --- 路径 ---
    CONFIG_PATH: str = str(PROJECT_ROOT / "config" / "config.yaml")
    FREQUENCY_WORDS_PATH: str = str(PROJECT_ROOT / "config" / "frequency_words.txt")
    AI_INTERESTS_PATH: str = str(PROJECT_ROOT / "config" / "ai_interests.txt")
    OUTPUT_DIR: str = str(PROJECT_ROOT / "output")
    LEGACY_SQLITE_PATH: str = str(PROJECT_ROOT / "output" / "news")

    # --- 调度（全局共享爬取） ---
    SHARED_NEWS_CRAWL_CRON: str = "*/15 * * * *"   # 每 15 分钟
    SHARED_RSS_CRAWL_CRON: str = "*/30 * * * *"    # 每 30 分钟

    # --- 自适应调度引擎 ---
    SCHEDULER_ACTIVE_INTERVAL_MINUTES: int = 15
    SCHEDULER_LOW_FREQ_INTERVAL_MINUTES: int = 60
    SCHEDULER_CONSECUTIVE_EMPTY_TO_DEMOTE: int = 3
    SCHEDULER_CONSECUTIVE_NONEMPTY_TO_PROMOTE: int = 2
    SCHEDULER_CROSS_SOURCE_DEDUP_ENABLED: bool = True
    SCHEDULER_CROSS_SOURCE_SIMILARITY_THRESHOLD: float = 0.75

    # --- 业务默认 ---
    DEFAULT_REPORT_MODE: Literal["daily", "current", "incremental"] = "daily"
    DEFAULT_AI_TRANSLATION: bool = True
    DEFAULT_TARGET_LANGUAGE: str = "zh-CN"
    DEFAULT_DELIVERY_CRON: str = "0 9 * * *"   # 每天 9:00

    # --- Mock 用户（认证未实现期间的临时方案） ---
    MOCK_USER_ID: int = 1
    MOCK_USER_EMAIL: str = "demo@trendradar.dev"

    # --- 认证模式（M6 起） ---
    # False（默认）：无 token 时回退 mock 用户，便于本地 demo
    # True：所有受保护端点必须带 Bearer JWT，否则 401
    AUTH_REQUIRED: bool = False

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """单例方式返回设置（被 FastAPI 依赖注入消费）"""
    return Settings()


settings = get_settings()