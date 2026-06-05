# TrendRadar 重构计划

> 版本：v2.0（基于 v6.8.1 重构）
> 目标：从单进程脚本工具 → 现代化多用户 Web 应用
> 制定时间：2026-06-03

---

## 一、需求总览

### 1.1 业务需求
- **保留功能**：数据爬取、数据存储、筛选策略、AI 分析/翻译、报告生成、智能推送（仅邮件）
- **用户可配置**：报告模式（daily/current/incremental）、AI 翻译开关与语言、推送邮箱、推送频率/时间段
- **开发人员配置**：AI 模型与 Key、爬虫平台与 RSS 源、关键词库、AI 兴趣描述、存储后端、调度策略默认值等

### 1.2 用户体系
- 多用户系统：注册/登录、独立账号
- 数据隔离策略：**爬取共享 + 筛选/翻译/报告生成按用户独立**
  - 全局共享：原始热榜数据、RSS 原始数据（节省爬取成本）
  - 用户独立：筛选结果、AI 翻译结果、报告快照、推送配置、推送历史
- 认证机制：**前端预留入口与页面，后端暂不实现**（后续可按邮箱+密码+JWT 补齐）

### 1.3 推送渠道
- **激活渠道**：仅邮件（SMTP）
- **保留代码**：飞书/钉钉/企微/Telegram/ntfy/Bark/Slack/Webhook 后端代码保留，前端入口隐藏

---

## 二、技术栈选型

| 层 | 技术 | 说明 |
|---|---|---|
| 前端 | Vue 3 + TypeScript + Vite + Naive UI + Pinia + Vue Router | 现代化轻量，中文生态友好 |
| 后端 API | FastAPI + Pydantic v2 + SQLAlchemy 2.0（async） | 类型安全，异步原生 |
| 数据库 | PostgreSQL 16 | 多用户并发写入 |
| ORM 迁移 | Alembic | 版本化管理 schema |
| 任务队列 | ARQ + Redis 7 | 与 FastAPI 异步范式一致 |
| 调度 | ARQ 内置 cron jobs | 替代原 timeline.yaml |
| AI 客户端 | 复用 `trendradar/ai/`（LiteLLM） | DeepSeek/OpenAI/Gemini/Anthropic/Ollama |
| 爬虫 | 复用 `trendradar/crawler/` | DataFetcher + RSSFetcher |
| 邮件 | aiosmtplib + Jinja2 模板 | 异步发送 |
| 部署 | docker-compose | 仅本地开发，5 个服务编排 |
| 测试 | pytest + pytest-asyncio + httpx | 后端为主 |

---

## 三、目标架构

### 3.1 服务拓扑（docker-compose）

```
┌──────────────────────────────────────────────────────────┐
│  浏览器  →  frontend(Vite dev :5173)  →  api(FastAPI :8000)│
└──────────────────────────────────────────────────────────┘
                                                │
                ┌───────────────────────────────┼───────────────┐
                ▼                               ▼               ▼
        postgres :5432                   redis :6379       worker(ARQ)
        （业务数据）                     （任务队列）       （爬取/筛选/推送）
```

### 3.2 代码结构

```
trendradar/                  # 复用：纯函数库
├── crawler/                 # ✅ 完全复用
├── ai/                      # ✅ 完全复用
├── notification/            # ✅ 复用（保留所有渠道，前端只暴露邮件）
├── report/                  # ✅ 复用（HTML 生成器）
└── utils/                   # ✅ 复用

app/                         # 🆕 新建：Web 应用层
├── main.py                  # FastAPI 入口
├── core/
│   ├── config.py            # 开发者级配置（环境变量 + .env）
│   ├── security.py          # 密码哈希/JWT 工具（预留）
│   ├── deps.py              # FastAPI 依赖项
│   └── exceptions.py
├── db/
│   ├── base.py              # SQLAlchemy Base
│   ├── session.py           # async session
│   └── migrations/          # alembic
├── models/                  # ORM 模型
│   ├── user.py
│   ├── user_preference.py
│   ├── shared_news.py       # 全局共享的爬取数据
│   ├── user_report.py       # 用户独立报告快照
│   ├── delivery_log.py      # 推送历史
│   └── rss_item.py
├── schemas/                 # Pydantic schemas
│   ├── user.py
│   ├── preference.py
│   ├── report.py
│   └── dashboard.py
├── api/
│   └── v1/
│       ├── auth.py          # 注册/登录（预留实现）
│       ├── users.py         # 用户信息
│       ├── preferences.py   # 个人偏好（报告模式/翻译/邮箱/频率）
│       ├── reports.py       # 报告列表/详情/手动触发
│       ├── dashboard.py     # 仪表盘
│       └── system.py        # 系统状态/平台/RSS 源（只读）
├── services/                # 业务编排
│   ├── crawl_service.py     # 全局共享爬取
│   ├── filter_service.py    # 用户独立筛选
│   ├── ai_service.py        # 用户独立 AI 分析/翻译
│   ├── report_service.py    # 用户独立报告生成
│   ├── delivery_service.py  # 邮件推送
│   └── user_service.py
├── tasks/                   # ARQ 任务
│   ├── worker.py            # ARQ WorkerSettings
│   ├── crawl_tasks.py       # 定时全局爬取
│   ├── pipeline_tasks.py    # 用户流水线（筛选→AI→报告→推送）
│   └── cron.py              # cron 配置
└── templates/
    └── email/
        ├── daily.html.j2
        └── digest.html.j2

web/                         # 🆕 新建：前端
├── src/
│   ├── main.ts
│   ├── App.vue
│   ├── router/
│   ├── stores/              # Pinia
│   ├── api/                 # axios 封装
│   ├── layouts/
│   ├── views/
│   │   ├── auth/            # Login/Register（预留）
│   │   ├── Dashboard.vue
│   │   ├── Reports.vue
│   │   ├── ReportDetail.vue
│   │   ├── Preferences.vue  # 报告模式+翻译+邮箱+频率
│   │   └── System.vue       # 只读的平台/RSS 状态
│   └── components/
├── vite.config.ts
├── tsconfig.json
└── package.json

deploy/
├── docker-compose.yml
├── Dockerfile.api
├── Dockerfile.worker
├── Dockerfile.frontend
└── .env.example

tests/                       # 🆕 新建
├── unit/
└── integration/

# 暂时保留（重构完成后删除）
web_legacy/                  # 旧 web/api_server.py + static/
docker_legacy/
```

---

## 四、数据模型设计（PostgreSQL）

| 表 | 关键字段 | 说明 |
|---|---|---|
| `users` | id, email, password_hash, status, created_at | 预留 password_hash 字段，认证暂不实现 |
| `user_preferences` | user_id(PK), report_mode, ai_translation_enabled, target_language, delivery_emails(JSON), delivery_cron, delivery_window | 用户可配置项 |
| `shared_news_snapshots` | id, platform_id, fetched_at, raw_data(JSONB) | 全局共享，按时间分区 |
| `shared_news_titles` | id, snapshot_id, title, url, rank, hash | 标题级数据 |
| `shared_rss_items` | id, feed_url, guid, title, link, published_at, content | 全局共享 RSS |
| `user_filter_results` | id, user_id, run_at, mode, stats(JSONB) | 用户独立筛选结果 |
| `user_reports` | id, user_id, generated_at, mode, html_path, summary(JSONB) | 报告快照 |
| `delivery_logs` | id, user_id, report_id, channel, status, error, sent_at | 推送历史 |

---

## 五、配置分层

| 层级 | 载体 | 内容 |
|---|---|---|
| 开发者级（环境变量 / `.env`） | `app/core/config.py` | 数据库连接、Redis、AI Key、SMTP 凭证、爬虫平台列表默认值、AI 兴趣描述路径、关键词文件路径 |
| 平台级（数据库 `platform_settings` 表，admin 可改） | DB | 平台/RSS 启用开关、AI 模型选择、全局调度频率 |
| 用户级（数据库 `user_preferences`） | DB（前端可改） | 报告模式、AI 翻译开关与语言、推送邮箱、推送频率/时间段 |

---

## 六、API 设计（v1）

| Method | Path | 说明 |
|---|---|---|
| POST | `/api/v1/auth/register` | 注册（预留 501） |
| POST | `/api/v1/auth/login` | 登录（预留 501） |
| GET | `/api/v1/users/me` | 当前用户信息 |
| GET | `/api/v1/preferences` | 获取个人偏好 |
| PUT | `/api/v1/preferences` | 更新个人偏好（前端核心配置页） |
| GET | `/api/v1/dashboard` | 仪表盘（最新报告 + 推送状态 + 统计） |
| GET | `/api/v1/reports` | 报告列表（分页） |
| GET | `/api/v1/reports/{id}` | 报告详情 |
| GET | `/api/v1/reports/{id}/html` | 报告 HTML |
| POST | `/api/v1/reports/trigger` | 手动触发一次流水线 |
| GET | `/api/v1/system/platforms` | 平台与今日数据量（只读） |
| GET | `/api/v1/system/rss-feeds` | RSS 源与今日数据量（只读） |
| GET | `/api/v1/delivery/logs` | 个人推送历史 |

---

## 七、前端页面规划

| 路由 | 页面 | 元素 |
|---|---|---|
| `/login` | 登录 | 邮箱+密码（预留） |
| `/register` | 注册 | 邮箱+密码+确认（预留） |
| `/dashboard` | 仪表盘 | 最新报告卡片、推送状态、热点 Top10、趋势图 |
| `/reports` | 报告列表 | 表格、按模式筛选、日期范围 |
| `/reports/:id` | 报告详情 | 内嵌 HTML、推送状态、操作（重发/下载） |
| `/preferences` | **配置中心**（核心页） | ① 报告模式 ② AI 翻译开关+语言 ③ 推送邮箱（多个）④ 推送频率（cron 表达式或预设：每天/每小时/工作日）⑤ 时间段 |
| `/system` | 系统状态（只读） | 平台/RSS 源、爬虫健康度、AI 配额 |

---

## 八、ARQ 任务流

```
[定时全局爬取]  shared_crawl_news()       cron: */15 * * * *
                shared_crawl_rss()        cron: */30 * * * *
                  ↓ 写入 shared_news_*

[每用户流水线] user_pipeline(user_id)     cron: 按用户 delivery_cron
                  ├─ filter_for_user()    根据偏好（mode + 关键词）
                  ├─ ai_translate_if_enabled()
                  ├─ ai_analyze_if_enabled()
                  ├─ generate_user_report()
                  └─ send_email_if_due()
```

---

## 九、重构里程碑（迭代规划）

| 阶段 | 目标 | 交付物 | 预计耗时 |
|---|---|---|---|
| **M0：脚手架** | 项目骨架可启动 | docker-compose 5 服务起得来；空 Vue 页面 + FastAPI healthz | 0.5 天 |
| **M1：数据层** | DB schema 与基础 CRUD | SQLAlchemy 模型 + Alembic 初始迁移；用户/偏好 CRUD API | 1 天 |
| **M2：共享爬取** | 全局爬取链路打通 | crawl_service 复用 trendradar/crawler 写入 PostgreSQL；ARQ cron 跑通 | 1 天 |
| **M3：用户流水线** | 单用户端到端打通 | filter/ai/report 服务；report API 可触发；HTML 生成正确 | 1.5 天 |
| **M4：邮件推送** | 邮件链路 + 推送历史 | aiosmtplib + Jinja2 模板；delivery_logs 落库 | 0.5 天 |
| **M5：前端核心页** | 配置中心 + 仪表盘 + 报告 | Preferences/Dashboard/Reports 三个核心视图 | 1.5 天 |
| **M6：登录预留** | 认证 UI + 路由守卫 | Login/Register 页面 + 临时 mock 用户 | 0.5 天 |
| **M7：清理与文档** | 删除 legacy、补 README | 重构前后对比 + 运行手册 | 0.5 天 |

**合计：约 7 个工作日**

---

## 十、风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 多用户场景 AI 配额耗尽 | 翻译/分析失败 | 配额预算 + 按用户限流 + 失败时降级到关键词模式 |
| PostgreSQL 长 JSONB 查询慢 | 列表分页卡 | 关键字段建索引，必要时拆冷表 |
| 邮件被识别为垃圾邮件 | 推送不到达 | 引导用户用 SPF/DKIM 已配置的 SMTP；后续加 SendGrid 适配器 |
| 旧 SQLite 数据如何迁移 | 历史数据丢失 | M2 提供一次性脚本：sqlite → postgres |
| 认证未实现期间的访问控制 | 数据被任意访问 | 仅本地开发场景，docker-compose 不暴露公网端口 + 全局固定 mock user_id=1 |
| 复用旧代码隐含的全局状态 | 多用户场景串数据 | 严格审查 `trendradar/__main__.py` 不被引入 web 进程，只复用纯函数模块 |

---

## 十一、待开发者后续确认（在 M1 开始前）

1. **AI 模型默认配置**：使用现有 `config.yaml` 中的 DeepSeek 配置作为初始默认值，还是切换其他？
2. **SMTP 凭证**：本地开发用 mailhog（占位）还是真实 SMTP 测试号？
3. **关键词库**：所有用户共用一套 `frequency_words.txt`，还是允许用户后期上传自己的关键词组？
4. **历史数据迁移**：现有 `output/news/` 下的 SQLite 数据是否需要迁移？

如以上确认完毕，即可启动 M0 阶段。