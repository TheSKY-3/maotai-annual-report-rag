# 茅台财报 RAG 问答系统 —— 一个容器同时提供网页界面与 REST API
#   docker compose up --build
#   网页: http://localhost:8000   API: http://localhost:8000/docs
FROM node:22-slim AS web

WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_ETAG_TIMEOUT=30 \
    HF_HUB_DOWNLOAD_TIMEOUT=60

WORKDIR /app

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

# 先装 CPU 版 torch，再装其余依赖（requirements 里的 torch 已满足，不会重复下载）
COPY requirements.txt .
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt

COPY . .

# React 界面由上面的 node 阶段构建，避免把构建机的 web/dist 带进镜像
COPY --from=web /web/dist /app/web/dist

# 模型不在构建期下载（国内网络坑）：启动时由 prepare_data.py 经 hf-mirror
# 补齐并 sha256 校验，落在数据卷里持久化
RUN python -c "import jieba; jieba.initialize()"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=600s --retries=5 \
  CMD curl -sf http://localhost:8000/health || exit 1

CMD ["bash", "docker/start.sh"]
