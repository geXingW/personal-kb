# syntax=docker/dockerfile:1
# PersonalKB 镜像：两阶段构建（前端 dist + 服务端运行时）
#
# 构建上下文必须是仓库根目录（含 app.py、server/、web/、docs/scripts/）：
#   docker build -t registry.example.com/personalkb/personalkb:0.1.0 .
# 网络受限（无法直连 pypi / npm / huggingface）时带代理构建：
#   docker build --build-arg HTTPS_PROXY=http://host.docker.internal:<代理端口> \
#                --build-arg HTTP_PROXY=http://host.docker.internal:<代理端口> -t ... .
#
# 说明：
# - pip 默认走清华源（国内环境友好）；海外环境可自行删除相关参数
# - torch 的 CPU 版安装收敛在 requirements.txt 内（直接 pin pytorch 官方 R2 CDN
#   的 wheel URL + sha256，按 python 版本/平台 marker 分发）：sentence-transformers
#   隐式依赖 torch，不 pin 会从 PyPI 拉 CUDA 完整版（wheel 539MB，安装体积 +4GB）；
#   刻意不用 --extra-index-url——pip 会把 numpy/jinja2 等通用依赖也解析到
#   download.pytorch.org（该域在部分网络环境下极慢）。放在 requirements 里
#   对任何构建系统都生效
# - 嵌入模型 bge-small-zh-v1.5（约 95MB）不联网下载：构建前先跑
#   python -X utf8 docs/scripts/fetch_model.py 预置到 build-assets/（不进 git，
#   CI 建议配缓存），构建时 COPY 进镜像 —— docker build 零 HF 网络依赖，
#   运行时零下载，杜绝"启动时下载失败 → 语义检索静默降级为关键词"的隐患

########## 阶段 1：构建前端（Vue3 SPA → dist） ##########
FROM node:20-alpine AS webbuild
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci --registry=https://registry.npmmirror.com
COPY web/ ./
RUN npm run build

########## 阶段 2：服务端依赖 + 模型 + 运行环境 ##########
FROM python:3.12-slim

# 代理（仅构建期使用，不带入运行时环境）
ARG HTTPS_PROXY=""
ARG HTTP_PROXY=""

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    # 运行时配置默认值（K8s 环境可用 env 覆盖）
    KB_DB_PATH=/app/data/personalkb.db \
    # KB_HOST 须与真实监听地址一致：既决定 `python app.py` 绑定哪里，也决定 MCP 是否放行
    # 经域名 / 内网 IP 的请求。代码默认 127.0.0.1（只监听回环），容器里必须显式设成 0.0.0.0
    KB_HOST=0.0.0.0

# sqlite3 CLI：备份/排障用（WAL 模式下不能直接 cp 数据库文件）
RUN apt-get update \
    && apt-get install -y --no-install-recommends sqlite3 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 1) 依赖层（代码变动不失效缓存；torch 的 CPU pin 在 requirements.txt 内，见文件头注释）
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# 2) 模型预置层：来自构建上下文 build-assets/（fetch_model.py 预下载，不进 git），
#    COPY 进镜像 —— 构建不访问 HF；目录缺失时本步报错，先跑 docs/scripts/fetch_model.py
COPY build-assets/models/bge-small-zh-v1.5 /app/models/bge-small-zh-v1.5
ENV KB_EMBED_MODEL=/app/models/bge-small-zh-v1.5

# sqlite-vec 扩展自检（坏在构建期暴露，而不是运行期静默降级）
RUN python -c "import sqlite3, sqlite_vec; c = sqlite3.connect(':memory:'); c.enable_load_extension(True); c.load_extension(sqlite_vec.loadable_path())"

# 3) 应用代码（web/dist 路径由根目录 app.py 按 __file__ 定位为 web/dist，勿改目录结构）
COPY app.py /app/app.py
COPY server/ /app/server/
# 运维脚本仓库侧在 docs/scripts/，进镜像固定为 /app/scripts/（kubectl exec 命令不随仓库路径变）
COPY docs/scripts/ /app/scripts/
COPY --from=webbuild /build/dist /app/web/dist

# 非 root 运行
RUN useradd -m -u 1000 app \
    && mkdir -p /app/data \
    && chown -R app:app /app

# 运行时禁用 HF 联网探测（模型已在本地路径 /app/models；若需运行时换模型请去掉此变量）
ENV HF_HUB_OFFLINE=1
USER app
WORKDIR /app
EXPOSE 8000

# 容器内必须监听 0.0.0.0（代码默认 127.0.0.1 只监听回环）。uvicorn CLI 不读 KB_HOST，
# 但应用读它来决定 MCP 的 Host 校验——所以上方 ENV 里也要设 KB_HOST=0.0.0.0，两处须一致
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
