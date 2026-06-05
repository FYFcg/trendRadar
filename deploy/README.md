# TrendRadar v2.0 — 本地开发部署指南

## 快速启动（M0 阶段）

### 1. 准备环境变量

```bash
cd deploy
cp .env.example ../.env
# 按需修改 ../.env 中的密钥与端口
```

### 2. 启动全部服务

```bash
cd deploy
docker compose up -d --build
```

启动完成后，5 个服务运行情况：

| 服务 | 地址 | 说明 |
|---|---|---|
| 前端 | http://localhost:5173 | Vue 3 SPA |
| API | http://localhost:8000/api/docs | FastAPI Swagger UI |
| API 健康检查 | http://localhost:8000/api/v1/healthz | 验证 API 存活 |
| API 就绪检查 | http://localhost:8000/api/v1/readyz | 验证数据库连通 |
| MailHog UI | http://localhost:8025 | 接收/查看测试邮件 |
| PostgreSQL | localhost:5432 | 用户/密码 trendradar/trendradar |
| Redis | localhost:6379 | 队列/缓存 |

### 3. 验证

```bash
# API 存活
curl http://localhost:8000/api/v1/healthz

# 就绪检查（验证 DB 连接）
curl http://localhost:8000/api/v1/readyz

# 前端
open http://localhost:5173
```

### 4. 查看日志

```bash
# 全部
docker compose logs -f

# 单个服务
docker compose logs -f api
docker compose logs -f worker
docker compose logs -f frontend
```

### 5. 停止与清理

```bash
# 停止
docker compose down

# 停止并清理数据卷（会删除数据库数据！）
docker compose down -v
```

## 阶段说明

- **M0**：脚手架完成，所有服务可启动，健康检查通过 ✅
- **M1**：DB schema + Alembic 初始迁移
- **M2**：共享爬取 + ARQ cron
- **M3**：用户独立筛选/AI/报告流水线
- **M4**：邮件推送（接 mailhog）
- **M5**：前端三大核心页接入真实 API
- **M6**：登录/注册路由与守卫
- **M7**：清理 legacy 与文档

## 故障排查

**容器启动失败**：
```bash
docker compose ps
docker compose logs <service-name>
```

**数据库连接失败**：
确保 postgres 容器健康（`docker compose ps` 显示 `healthy`），且 `.env` 中的 DATABASE_URL 与容器配置匹配。

**前端访问报错**：
进入容器查看 npm 安装情况：
```bash
docker compose exec frontend sh
ls node_modules
```