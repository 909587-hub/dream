# syntax=docker/dockerfile:1
# 单容器镜像：阶段 1 用 Node 构建前端，阶段 2 用 Python 运行后端并托管前端产物。

# ---------- 阶段 1：构建前端 ----------
FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- 阶段 2：运行时 ----------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data \
    CONFIG_PATH=/app/config/models.json \
    FRONTEND_DIST=/app/frontend/dist

WORKDIR /app

# 封面标题/关键信息叠加需要中文字体（均为可免费商用的开源字体）：
# 思源黑体/宋体（Noto CJK）、文鼎楷体/明体（Arphic）、文泉驿微米黑；另有仓库内置的 OFL 字体
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        fonts-noto-cjk \
        fonts-arphic-ukai \
        fonts-arphic-uming \
        fonts-wqy-microhei \
        fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

# 依赖从锁文件安装（backend/requirements.lock 由 Python 3.12 干净环境 pip freeze 生成）
COPY backend/requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock

# 后端代码、迁移、导入脚本、模型配置、前端构建产物
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./alembic.ini
COPY backend/scripts ./scripts
COPY config ./config
COPY --from=frontend /build/frontend/dist ./frontend/dist

RUN mkdir -p /app/data/assets

# 单人本地工具：不切非 root 用户，避免宿主机 bind mount 的 data/ 目录权限不匹配（见 docker-compose.yml 的说明）
EXPOSE 8001
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/api/health', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]
