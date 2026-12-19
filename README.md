# PersonalKB 个人知识库

> 面向小团队的私有知识库服务：**人**在 Web 端管理知识，**AI Agent** 通过远程 MCP 工具在对话中读写同一套数据，本地轻量向量模型提供语义检索。无需 GPU、无需外部服务，单机即可部署。

## 核心特性

- **MCP 原生**：远程统一 MCP Server（Streamable HTTP），Agent 配置 URL + 个人 API Key 即可接入，服务端按 Key 识别用户；
- **对话即操作**：Agent 对话中"把当前对话存入知识库 / 检索 / 删除 / 贡献给团队"，与 Web 端实时同步；
- **私有隔离 + 引用式共享**：默认只看自己的，主动贡献才进团队共享库，撤回即失效，数据不复制；
- **轻量混合检索**：本地 bge-small-zh-v1.5 嵌入 + sqlite-vec 向量检索，关键词 FTS5 双路召回、RRF 融合；
- **文件入库**：txt / md / pdf / docx 上传解析（≤10MB），自动分块、嵌入、索引；
- **数据看板**：个人统计 + 全局趋势，事件级埋点。

## 架构

```mermaid
flowchart LR
    W[Web 浏览器<br/>Vue3 SPA] -- JWT --> REST[REST API /api]
    A[AI Agent<br/>Claude / Cursor / CodeX 等] -- Bearer API Key --> MCP[MCP Server /mcp]
    REST --> CORE[核心服务<br/>文档 / 分块 / 贡献 / 统计]
    MCP --> CORE
    CORE --> EMB[嵌入服务<br/>bge-small-zh-v1.5]
    CORE --> DB[(SQLite<br/>业务表 + FTS5 + sqlite-vec)]
    EMB --> DB
```

单进程单体服务：REST API 与 MCP Server 同进程、同数据层，行为永远一致；SQLite 单文件承载全部存储（元数据 + 全文索引 + 向量），零运维。

## 技术栈

| 层 | 选型 |
|---|---|
| 后端 | Python 3.12 · FastAPI · SQLModel · MCP 官方 Python SDK |
| 存储 | SQLite（WAL）+ FTS5（中文 bigram）+ sqlite-vec（vec0 虚表） |
| 嵌入 | sentence-transformers · BAAI/bge-small-zh-v1.5（512 维，~95MB，CPU 可跑） |
| 文件解析 | pypdf（pdf）· python-docx（docx） |
| 前端 | Vue 3 · Vite · Ant Design Vue · Pinia |

## 快速开始

### 1. 后端（仓库根目录）

```bash
python -m venv .venv                                    # Python 3.12
.venv/Scripts/python -m pip install -r requirements.txt    # Windows
# .venv/bin/python -m pip install -r requirements.txt      # Linux/macOS

.venv/Scripts/python -m uvicorn app:app --reload --port 8000
```

- 启动时自动建库（幂等），并预热嵌入模型：默认优先加载 `build-assets/` 内预置模型（`docs/scripts/fetch_model.py` 下载，零联网、版本随仓库钉死）；未预置的新环境首次运行自动从 HF 下载（国内网络可设 `HF_ENDPOINT=https://hf-mirror.com` 加速）；
- 交互式 API 文档：<http://127.0.0.1:8000/docs>；
- 造演示数据（一个虚构的 6 人软件团队：6 个演示账号 / 160 余篇示例文档 / 贡献与项目 / 点赞 / API Key / 近 120 天事件，幂等）：

```bash
.venv/Scripts/python -X utf8 docs/scripts/seed.py            # 加 --reset 清空重建
```

> 演示数据仅供本地体验：`seed.py` 预置的演示账号可以**免密登录**（其中张三是管理员），请勿在对外公开的实例上运行。演示库里另有一把内置演示密钥（属于张三，运行 seed 时会打印明文），可直接用于体验 MCP。

### 2. 前端（可选）

仓库已内置构建好的 `web/dist`，后端启动后直接访问 <http://127.0.0.1:8000> 就是页面；只在修改前端源码时才需要 Node.js：

```bash
cd web
npm install
npm run dev          # http://localhost:5173，/api 自动代理到 127.0.0.1:8000
npm run build        # 构建产物 web/dist 由后端直接托管（构建后访问 http://127.0.0.1:8000 即页面）
```

### 3. Agent 接入 MCP

1. Web 端登录（演示账号一键登录；钉钉扫码为可选功能）→ **个人中心** 创建 API Key（`kb_sk_` 前缀，明文仅显示一次）；
2. Agent 客户端配置：

```json
{
  "mcpServers": {
    "personal-kb": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": { "Authorization": "Bearer kb_sk_xxx" }
    }
  }
}
```

3. 可用工具（10 个，均以**当前密钥所有者**身份操作）：

| 工具 | 说明 |
|---|---|
| `kb_search` | 混合检索（scope：all / private / shared） |
| `kb_add_document` | 新建文档（source 记为 agent） |
| `kb_save_conversation` | 把对话消息格式化为 markdown 存入知识库 |
| `kb_get_document` / `kb_update_document` / `kb_delete_document` | 读取 / 更新（自动重嵌入）/ 删除文档 |
| `kb_list_documents` | 文档列表（关键词 / 标签过滤） |
| `kb_contribute_document` / `kb_revoke_contribution` | 贡献到团队共享库 / 撤回 |
| `kb_stats` | 我的文档数 / 贡献数 / 近 30 天检索次数 |

## Docker 部署

### 构建镜像

```bash
python -X utf8 docs/scripts/fetch_model.py    # 1) 预下载嵌入模型到 build-assets/（不进 git）
docker build -t personalkb:0.1.0 .            # 2) 构建上下文必须是仓库根目录，零 HF 网络依赖
```

### 镜像内目录与挂载

| 容器内路径 | 内容 | 挂载方式 |
|---|---|---|
| `/app/data` | SQLite 数据库（`personalkb.db` + `-wal`/`-shm`） | **唯一需要挂载的目录**：宿主机目录 / PVC → `/app/data`，否则容器重建数据全丢 |
| `/app/models/bge-small-zh-v1.5` | 嵌入模型（~95MB，构建时已 COPY 进镜像，`KB_EMBED_MODEL` 默认指向此路径） | 已在镜像内，无需挂载、无需联网下载 |
| `/app/app.py` · `/app/server/` · `/app/scripts/` · `/app/web/dist` | 后端代码、运维脚本、前端产物（均已 COPY 进镜像） | 已在镜像内，无需挂载 |

### 运行

```bash
docker run -d --name personalkb \
  -p 8000:8000 \
  -v /srv/personalkb/data:/app/data \
  -e KB_JWT_SECRET=<长期随机密钥> \
  personalkb:0.1.0
```

配置全部走环境变量（见下节），无配置文件需挂载；K8s 部署清单见 [docs/DEPLOY_K8S.md](docs/DEPLOY_K8S.md)。钉钉扫码登录是可选功能：设置 `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET`（企业内部应用凭证）后启用，未设置时登录页只有演示账号——工号即用户名，未匹配自动建号（member），回调域名为本站 `/login`。

## 配置（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `KB_DB_PATH` | `data/personalkb.db` | SQLite 文件路径 |
| `KB_JWT_SECRET` | 进程内随机 | JWT 签名密钥；**长期运行必须显式设置**，否则重启后 token 全失效 |
| `KB_JWT_EXPIRE_HOURS` | `24` | JWT 有效期 |
| `KB_BCRYPT_ROUNDS` | `12` | 占位密码哈希轮数（密码登录已下线；测试可调低提速） |
| `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET` | 空 | 钉钉扫码登录（可选）：两项都设置才启用；凭证不要写进代码或提交到仓库 |
| `KB_CORS_ORIGINS` | `http://localhost:5173,…` | CORS 白名单，逗号分隔 |
| `KB_HOST` / `KB_PORT` | `127.0.0.1` / `8000` | `python app.py` 入口使用，默认只监听本机；uvicorn CLI 用 `--host/--port`。部署到服务器或容器须设 `KB_HOST=0.0.0.0`（同时让 MCP 放行经域名 / 内网 IP 的请求） |
| `KB_EMBED_MODEL` | 优先 `build-assets/models/bge-small-zh-v1.5`（未预置时 `BAAI/bge-small-zh-v1.5`） | 嵌入模型（切换维度需重建索引） |
| `KB_EMBED_BACKEND` | `auto` | `auto`=真实模型（失败降级 off）· `fake`=测试词袋哈希 · `off`=禁用（纯 FTS） |
| `KB_EMBED_DIM` | `512` | 嵌入维度（与模型匹配） |

## 测试与维护脚本

```bash
.venv/Scripts/python -m pytest -q                        # 264 例单元测试（临时库，互不影响）
.venv/Scripts/python -m uvicorn app:app --port 8321 &
.venv/Scripts/python -X utf8 docs/scripts/smoke.py http://127.0.0.1:8321    # 真实进程冒烟
.venv/Scripts/python -X utf8 docs/scripts/rebuild_index.py    # 模型/维度变更后全量重建检索索引
```

## 目录结构

```text
├─ app.py                 # 服务入口：路由挂载、CORS、SPA 托管（uvicorn app:app）
├─ server/                # FastAPI 单体（REST + MCP 同进程）
│  ├─ api/                # REST 路由：auth / keys / documents / search / stats / projects / growth / users
│  ├─ mcp_server/         # MCP 工具定义、API Key 认证中间件、Streamable HTTP 传输
│  ├─ services/           # 文档 / 项目 / 分块 / 嵌入 / 混合检索 / 成长 / 统计 / 安全 / 事件埋点 / 钉钉
│  └─ db/                 # SQLModel 表模型 + engine（WAL、外键 PRAGMA）
├─ web/                   # Vue3 SPA（views：登录 / 检索 / 我的知识库 / 文档编辑 / 团队共享 / 项目协作 / 统计 / 看板 / 个人中心 / 知识农场）
├─ tests/                 # pytest（15 个文件）：auth / dingtalk / keys / documents / upload / search / stats / mcp / projects / likes / growth / users / health / db
└─ docs/                  # DESIGN.md（设计）/ DEPLOY_K8S.md（部署）/ deploy/k8s（部署清单）/ scripts（fetch_model / seed / smoke / rebuild_index）
```

## 项目进度

| 里程碑 | 内容 | 状态 |
|---|---|---|
| D1–D2 | 骨架：用户 / 密钥 / 文档 CRUD + 隔离规则 | ✅ |
| D3 | 分块 + 嵌入 + sqlite-vec + FTS 混合检索 | ✅ |
| D4 | MCP Server + 10 个工具 | ✅ |
| D5 | Web UI 全页面 | ✅ |
| D6 | 文件上传解析 + 统计看板 | ✅ |
| D7 | 联调与部署：K8s 部署套件、/api/health、钉钉扫码登录 | 🚧 进行中 |
| 增量 | 项目协作 / 项目分享 / 点赞 / 用户搜索；成长体系（知识分 / 7 级 / 17 枚勋章）；演示账号可切换 | ✅ |

更多设计细节（需求决策记录、数据模型、错误码约定、安全设计）见 [docs/DESIGN.md](docs/DESIGN.md)；服务端细节见 [server/README.md](server/README.md)。

## 许可证

本项目基于 [Apache License 2.0](LICENSE) 开源：可自由使用、修改、分发与商用，需保留许可证与版权声明。
