# PersonalKB Server

FastAPI 单体服务：REST API（`/api`）、MCP Server（`/mcp`，Streamable HTTP）与 Web 前端静态托管（`web/dist`）同进程、同数据层。设计依据：`docs/DESIGN.md`；部署见 `docs/DEPLOY_K8S.md`。进度：里程碑 D1–D6 已交付，D7（联调与部署）进行中，详见根 `README.md`「项目进度」。

## 环境与启动

```bash
python -m venv .venv                       # 仓库根目录执行，Python 3.12
.venv/Scripts/python -m pip install -r requirements.txt   # Windows
# .venv/bin/python -m pip install -r requirements.txt     # Linux/macOS

.venv/Scripts/python -m uvicorn app:app --reload --port 8000
```

启动时自动建库（SQLite，幂等）、预热嵌入模型并启动 MCP session manager。交互式文档：http://127.0.0.1:8000/docs；存在 `web/dist` 时根路径返回前端页面，否则跳转到 `/docs`。

## 测试与冒烟

```bash
.venv/Scripts/python -m pytest -q                        # 单元测试（根 README.md 记载 264 例；临时库，每例前清表，互不影响）
.venv/Scripts/python -m uvicorn app:app --port 8321 &
.venv/Scripts/python -X utf8 docs/scripts/smoke.py http://127.0.0.1:8321    # 真实进程冒烟（前置：先跑 docs/scripts/seed.py 预置演示账号）
.venv/Scripts/python -X utf8 docs/scripts/rebuild_index.py    # 模型/维度变更后全量重建检索索引
```

## 配置（环境变量）

下表与 `server/config.py` 逐项对应（导入时读取一次，测试须在导入前设置，见 `tests/conftest.py`）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `KB_DB_PATH` | `data/personalkb.db` | SQLite 文件路径 |
| `KB_JWT_SECRET` | 进程内随机 | JWT 签名密钥；**长期运行必须显式设置**，否则重启后 token 全失效 |
| `KB_JWT_EXPIRE_HOURS` | `24` | JWT 有效期（小时） |
| `KB_BCRYPT_ROUNDS` | `12` | bcrypt 轮数；目前只用于给占位密码生成哈希（密码登录已下线），测试可调低提速 |
| `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET` | 空 | 钉钉扫码登录（可选）：两项齐全才启用（`/auth/dingtalk/config` 返回 `enabled=true`）；缺任一项入口隐藏、登录接口 404 |
| `KB_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | CORS 白名单，逗号分隔 |
| `KB_HOST` / `KB_PORT` | `127.0.0.1` / `8000` | `python app.py` 入口使用，默认只监听本机；`uvicorn` CLI 请用 `--host/--port`。部署到服务器或容器须设 `KB_HOST=0.0.0.0`（同时让 MCP 放行经域名 / 内网 IP 的请求） |
| `KB_EMBED_MODEL` | 仓库内 `build-assets/models/bge-small-zh-v1.5` 存在则用它，否则 `BAAI/bge-small-zh-v1.5` | 嵌入模型（本地路径或 HF 仓库 id；切换后需重建索引） |
| `KB_EMBED_BACKEND` | `auto` | `auto`=真实模型（加载失败则进程内降级为 off）· `fake`=测试用词袋哈希向量 · `off`=禁用（纯关键词） |
| `KB_EMBED_DIM` | `512` | 嵌入维度（须与模型一致，否则跳过向量并降级） |

注意：
- `uvicorn` 命令行方式不读 `KB_HOST/KB_PORT`，端口用 `--port` 传。
- 钉钉扫码登录是可选功能：`KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET` 两项齐全才启用，未配置时登录入口隐藏、登录接口返回 404。凭证只从环境变量读取，不要写进代码或提交到仓库。
- `HF_ENDPOINT` 不经 `config.py`：`server/services/embeddings.py` 以 `setdefault` 默认 `https://hf-mirror.com`，已设置则沿用；`HF_HUB_OFFLINE` 仅由 `Dockerfile` 在镜像内设为 1，代码不读取。

## 错误约定（§8.3）

状态码 400/401/403/404/409/413/502（`429` 限流未实现）；响应体统一 `{"detail": {"code": "...", "message": "..."}}`。
参数校验失败已从 FastAPI 默认的 422 映射为 400（`code=invalid_params`，附 `errors` 列表）。不可见资源一律 404（不泄露存在性），可见但无权的写操作 403。services 层抛出的 `DomainError` 由 `app.py` 的全局处理器转换；MCP 工具把同一错误码转成 `ToolError`（message 为 JSON 文本）。

## 结构

```
server/
├─ config.py              # 环境变量配置（Settings，导入时读取一次）
├─ db/
│  ├─ models.py           # SQLModel 表模型：12 张业务表的唯一 schema 来源（虚表不在此定义）
│  └─ session.py          # engine（WAL + 外键 PRAGMA + sqlite-vec 加载）、get_session、init_db（建表 + 虚表 DDL + users.post 迁移）、get_connection
├─ api/                   # REST 路由（挂载前缀 /api，见根目录 app.py）
│  ├─ deps.py             # get_current_user：JWT / API Key 双通道认证
│  ├─ errors.py           # api_error：统一错误结构
│  ├─ auth.py             # 演示账号登录、钉钉扫码登录、/me
│  ├─ keys.py             # API Key 列表 / 创建 / 吊销
│  ├─ documents.py        # 文档 CRUD、上传、贡献/撤回、点赞、项目分享
│  ├─ search.py           # POST /search 混合检索
│  ├─ stats.py            # 个人统计 / 全局看板 / 全局热词
│  ├─ projects.py         # 项目 CRUD、成员管理、项目文档
│  ├─ growth.py           # 成长体系总览
│  └─ users.py            # 用户搜索
├─ mcp_server/            # MCP（/mcp，Streamable HTTP）
│  ├─ app.py              # register_mcp（认证中间件 + /mcp 307 跳转 + mount）、mcp_lifespan
│  ├─ auth.py             # API Key 认证中间件，user_id 写入 contextvar
│  └─ tools.py            # 10 个 kb_* 工具
└─ services/              # 领域逻辑（REST 与 MCP 复用）
   ├─ documents.py        # 文档域：校验、可见性谓词、序列化、文件解析、写流程
   ├─ projects.py         # 项目域：成员与可见性、增删改、解散
   ├─ search.py           # 索引维护、向量/关键词召回、RRF 融合、vector_status
   ├─ chunker.py          # 分块与 bigram 切分
   ├─ embeddings.py       # 嵌入单例（real / fake / off 三种后端）
   ├─ growth.py           # 知识分规则、等级、勋章
   ├─ stats.py            # 日聚合口径、个人三指标（kb_stats 复用）
   ├─ security.py         # bcrypt / JWT / API Key
   ├─ events.py           # 事件埋点（EVENT_TYPES 白名单）
   ├─ dingtalk.py         # 钉钉三步换证
   ├─ demo_accounts.py    # 演示账号白名单
   └─ errors.py           # DomainError
```

各 `__init__.py`：除 `mcp_server/__init__.py`（再导出 `register_mcp` / `mcp_lifespan`）外均为空文件。

数据层约定：业务表用 SQLModel（Pydantic + SQLAlchemy 2.0 二合一）定义与查询，12 张表全部在 `db/models.py`，外键一律 `ON DELETE CASCADE`（依赖连接级 `PRAGMA foreign_keys = ON`）；FTS5 / vec0 两张虚表不在 ORM 里，由 `db/session.py::init_db` 以原生 DDL 幂等创建——`chunks_fts` 始终创建，`chunks_vec` 仅在 sqlite-vec 扩展加载成功时创建；虚表不参与外键级联，删除文档前须显式清索引（`services/search.py::purge_document_index`）。
