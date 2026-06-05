---
name: TrendRadar Web 平台重构状态
description: TrendRadar v2.0 多用户 Web 重构（M0-M7 全部完成）的技术栈与关键决策
type: project
---

TrendRadar v2.0 多用户 Web 重构 M0–M7 全部完成（截至 2026-06-03）。详细设计见 REFACTOR_PLAN.md，运行手册见 REFACTOR_README.md。

**Why:** v1 单进程脚本扩展为多用户 SaaS 形态；保留 v1 入口（trendradar/、web_legacy/）确保向后兼容。

**How to apply:** 后续工作优先编辑 v2 代码（app/ + web/），不要改动 trendradar/ 与 web_legacy/。如用户报告问题，先确认其使用 v1 还是 v2 入口。

## 技术栈
- 后端：FastAPI + SQLAlchemy 2.0(async) + Pydantic v2 + alembic（app/main.py）
- 任务：ARQ + Redis（app/tasks/worker.py）
- DB：生产 PostgreSQL / 本地 SQLite，通过 DATABASE_URL 切换
- 前端：Vue 3 + TS + Vite + Naive UI + Pinia（web/）
- 邮件：aiosmtplib + Jinja2，本地 mailhog/aiosmtpd

## 关键决策
- 数据隔离：shared_* 共享层 + user_* 按 user_id 隔离
- 认证双轨：app/core/config.py 的 AUTH_REQUIRED 开关；false 回退 mock 用户（demo@trendradar.dev），true 强制 JWT
- JWT 无状态登出（前端清 token，黑名单留作 v2.1+）
- AI 默认 DeepSeek；frequency_words.txt 全用户共用
- macOS 陷阱：pip 报 libexpat 时前置 DYLD_LIBRARY_PATH=/opt/homebrew/opt/expat/lib