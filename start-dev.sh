#!/bin/bash
# ============================================
# TrendRadar v2.0 本地裸启动脚本（不依赖 Docker）
# 仅启动 FastAPI，DB/Redis/Worker 需另行配置
# ============================================

set -e

cd "$(dirname "$0")"

# macOS Darwin 26+ 兼容（pyexpat/libexpat 问题）
if [[ "$(uname)" == "Darwin" ]]; then
    export DYLD_LIBRARY_PATH="/opt/homebrew/lib:${DYLD_LIBRARY_PATH}"
fi

# 优先使用 .venv
PYTHON=".venv/bin/python"
UVICORN=".venv/bin/uvicorn"

if [ ! -f "$PYTHON" ]; then
    echo "❌ 未找到 .venv/bin/python，请先创建虚拟环境："
    echo "   python3.12 -m venv .venv"
    echo "   .venv/bin/pip install -r app/requirements.txt"
    exit 1
fi

PORT="${API_PORT:-8000}"

echo "🚀 启动 TrendRadar API（开发模式）"
echo "   - 地址：http://localhost:${PORT}"
echo "   - 文档：http://localhost:${PORT}/api/docs"
echo "   - 健康：http://localhost:${PORT}/api/v1/healthz"
echo ""
echo "ℹ️  注意：当前为裸启动模式，未启动 PostgreSQL/Redis/Worker"
echo "   完整服务请使用：cd deploy && docker compose up -d"
echo ""

exec "$UVICORN" app.main:app \
    --host 0.0.0.0 \
    --port "$PORT" \
    --reload