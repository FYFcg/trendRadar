# TrendRadar v2.0 — 运行手册

> 重构后的现代多用户 Web 应用版本。完整设计参见 [REFACTOR_PLAN.md](REFACTOR_PLAN.md)。
> 保留的 v1 单进程脚本仍可用，相关代码位于 [`trendradar/`](trendradar/) 与 [`web_legacy/`](web_legacy/)。

## 一、技术栈

| 层 | 选型 | 入口 |
|---|---|---|
| 前端 | Vue 3 + TS + Vite + Naive UI + Pinia | [`web/`](web/) |
| 后端 API | FastAPI + SQLAlchemy 2.0(async) + Pydantic v2 | [`app/main.py`](app/main.py) |
| 任务队列 | ARQ + Redis | [`app/tasks/worker.py`](app/tasks/worker.py) |
| 数据库 | PostgreSQL（生产） / SQLite（本地） | [`app/db/session.py`](app/db/session.py) |
| 邮件 | aiosmtplib + Jinja2 | [`app/services/delivery_service.py`](app/services/delivery_service.py) |
| 复用 | trendradar/crawler · ai · report · utils | [`trendradar/`](trendradar/) |

## 二、目录速览

```
app/                  # 新：Web 应用层（API + 服务 + 任务）
├─ api/v1/            #   auth · users · preferences · reports · delivery · dashboard · system · health
├─ core/              #   config / deps / security / exceptions
├─ db/                #   base + async session + alembic migrations
├─ models/            #   user · user_preference · shared_news · user_report · delivery_log
├─ schemas/           #   Pydantic v2 输入输出
├─ services/          #   crawl / filter / report / delivery / dashboard / preference / user
├─ tasks/             #   ARQ worker：heartbeat / shared_news_crawl / user_pipeline / fan_out
└─ templates/email/   #   digest.html.j2

web/                  # 新建：前端（Vite + Naive UI）
├─ src/views/         #   Dashboard / Reports / ReportDetail / Preferences / System / auth/*
├─ src/stores/        #   auth (Pinia)
├─ src/router/        #   含 requiresAuth 守卫
└─ src/api/           #   axios + 全套类型定义

trendradar/           # v1 复用代码：crawler / ai / report / utils
scripts/              # 端到端 smoke 脚本
web_legacy/           # v1 web/api_server.py 备份
```

## 三、本地启动（本地 SQLite + 无 Redis 模式）

### 1. Python 依赖

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r app/requirements.txt
# macOS 上若 pip 报 libexpat 错，执行命令前加：
#   DYLD_LIBRARY_PATH=/opt/homebrew/opt/expat/lib
```

### 2. 配置

复制 `.env.example` → `.env`，按需调整。本地默认值已可用：

```env
DATABASE_URL=sqlite+aiosqlite:///./output/trendradar_dev.sqlite
REDIS_URL=redis://localhost:6379/0
SMTP_HOST=localhost          # 本地 mailhog/aiosmtpd
SMTP_PORT=1025
AUTH_REQUIRED=false          # M6: false 时允许无 token 访问（mock 用户）
```

### 3. 初始化 / 迁移数据库

```bash
PYTHONPATH=. .venv/bin/alembic upgradehead
# 或：python -m app.scripts.init_db （若提供）
```

### 4. 启动后端 API

```bash
PYTHONPATH=. .venv/bin/uvicorn app.main:app --reload --port 8000
```
- API 文档：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/api/v1/healthz

### 5. 启动 ARQ worker（可选，需 Redis）

```bash
PYTHONPATH=. .venv/bin/arq app.tasks.worker.WorkerSettings
```

无 Redis 时可用 inline 模式手动触发：

```bash
curl -X POST 'http://127.0.0.1:8000/api/v1/system/crawl?inline=true'
```

### 6. 启动前端 dev server

```bash
cd web
npm install
npm run dev          # http://localhost:5173
```

## 四、API 总览（v1）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/healthz` `/readyz` `/version` | 健康检查 |
| POST | `/api/v1/auth/register` `/login` `/logout` | 认证（M6） |
| GET | `/api/v1/users/me` | 当前用户 |
| GET / PUT | `/api/v1/preferences` | 用户偏好 |
| GET | `/api/v1/dashboard` | 仪表盘聚合（M5） |
| GET | `/api/v1/reports` `/reports/{id}` `/reports/{id}/html` | 报告列表/详情/HTML |
| POST | `/api/v1/reports/trigger` | 手动触发流水线 |
| POST | `/api/v1/reports/{id}/resend` | 重发邮件 |
| GET | `/api/v1/delivery/logs` | 推送日志 |
| GET | `/api/v1/system/platforms` `/rss-feeds` | 平台/RSS 状态（只读） |
| POST | `/api/v1/system/crawl` | 手动触发共享爬取 |
| POST | `/api/v1/system/rss-crawl` | 手动触发共享 RSS 抓取（inline/queued） |

## 五、ARQ 任务

| 任务 | 触发 | 说明 |
|---|---|---|
| `heartbeat` | cron 每 15 分钟 | 心跳 |
| `shared_news_crawl` | cron `*/15 * * * *` | 全局共享热榜爬取 |
| `shared_rss_crawl` | cron `*/30 * * * *` | RSS 抓取（feedparser，按 feed_id+guid 去重） |
| `user_pipeline(user_id)` | enqueue 调用 | 单用户 filter → report → deliver |
| `fan_out_user_pipelines` | cron `0 * * * *` | 每小时整点扫所有 active user 入队 |

## 六、端到端 smoke 脚本

```bash
PYTHONPATH=. .venv/bin/python scripts/smoke_crawl_service.py     # M2
PYTHONPATH=. .venv/bin/python scripts/smoke_delivery_service.py  # M4 (含 dummy SMTP)
```

## 七、Docker（生产参考）

`deploy/` 下提供了 5 个服务编排（api/worker/frontend/postgres/redis）：

```bash
cd deploy
cp .env.example .env
docker compose up -d
```

详细参见 [`deploy/README.md`](deploy/README.md)。

## 八、认证模式

M6 支持两种模式：

| 模式 | `AUTH_REQUIRED` | 行为 |
|---|---|---|
| **本地 demo（默认）** | `false` | 无 token 时回退到 mock 用户（id=1, email=demo@trendradar.dev）；前端登录页可用，也可"以 demo 身份继续" |
| **生产** | `true` | 所有受保护端点必须带 `Authorization: Bearer <jwt>`；未登录访问跳转 `/login` |

前端通过 `VITE_AUTH_REQUIRED=true` 同步开启路由守卫。

## 九、数据隔离策略

- **共享层**：`shared_news_snapshots` / `shared_news_titles` / `shared_rss_items`（所有用户共用）
- **用户层**：`user_preferences` / `user_reports` / `delivery_logs`（按 `user_id` 严格隔离）

## 十、与 v1 共存

- v1 单进程脚本入口：`python -m trendradar`
- v2 完全独立，不会触发 v1 的 `trendradar/__main__.py` 副作用
- 注意：v1 的 `trendradar/crawler/rss/fetcher.py` 不被 v2 直接 import（v2 用 feedparser 独立实现以避免顶层副作用）；v2 仍复用 `trendradar/crawler/fetcher.py`（热榜）通过 importlib 加载

## 十一、开发约定

- Pydantic v2，所有 schemas 使用 `ConfigDict(from_attributes=True)`
- SQLAlchemy 2.0 异步 ORM，禁止在 service 层直接调 sync API
- 时间字段统一存 UTC（PG aware / SQLite naive，跨方言比较时显式 strip tzinfo）
- 异常体系：`AppException` 子类（`ResourceNotFound` / `Unauthorized` / `ConflictError` 等）

## 十二、里程碑完成情况

| 里程碑 | 状态 | 关键交付 |
|---|---|---|
| M0 脚手架 | ✅ | docker-compose 5 服务 + 空骨架 |
| M1 数据层 | ✅ | 8 张表 + alembic 迁移 + 用户/偏好 CRUD |
| M2 共享爬取 | ✅ | crawl_service + ARQ cron + SQLite→PG 迁移 |
| M3 用户流水线 | ✅ | filter/report 服务 + 报告 API + ARQ user_pipeline |
| M4 邮件推送 | ✅ | aiosmtplib + 模板 + delivery_logs + 重发 API |
| M5 前端核心页 | ✅ | Dashboard 真实指标 + System 表格 + Preferences |
| M6 登录 | ✅ | bcrypt + JWT + auth store + 路由守卫 |
| M7 清理与文档 | ✅ | 本运行手册 |

## 十三、下一步建议（v2.1+）

- 多用户 RSS 订阅独立化（共享层下沉）
- AI 翻译/分析挂入 `user_pipeline`（已预留 hook）
- 通知渠道扩展前端入口（飞书/钉钉/企微 — 后端已就绪）
- Token 黑名单（logout 时写 Redis）
- 监控指标（Prometheus exporter）