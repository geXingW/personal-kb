# PersonalKB 个人知识库 — 设计文档

> 版本：V1.1（2026-11-28）· 按最终实现订正 · 用途：项目设计与开发依据

---

## 1. 项目概述

**一句话定位**：一个面向团队的私有知识库服务，向 Agent 开放一套远程 MCP 工具，让"人"在 Web 端、"Agent"在对话中，用同一套后端管理知识，并以轻量向量模型实现语义检索。

**目标用户**：小团队（≤ 50 人，单机部署）的成员与其使用的 AI Agent（Claude / Cursor / CodeX 等）。

**核心卖点**：
1. **MCP 原生**：远程统一 MCP Server（Streamable HTTP），Agent 配 URL + 个人 API Key 即可接入，服务端按 Key 识别用户；
2. **对话即操作**：Agent 对话中"把当前对话存入知识库 / 检索 / 删除 / 贡献给团队"，与 Web 端实时同步；
3. **私有隔离 + 引用式共享**：默认只看自己的，主动贡献才进团队共享库，撤回即失效；
4. **轻量语义检索**：本地 bge-small-zh-v1.5 嵌入 + sqlite-vec 向量检索，关键词 FTS 混合，无需 GPU、无需外部服务；
5. **数据看板**：个人统计 + 全局趋势，事件级埋点。

## 2. 需求与决策记录

### 2.1 已确认决策（与需求方对齐）

| 编号 | 决策项 | 结论 |
|---|---|---|
| D1 | MCP 部署形态 | **远程统一 MCP Server**（Streamable HTTP），Agent 配 URL + API Key 接入 |
| D2 | 贡献语义 | **引用式**：贡献 = 发布共享引用，原作者删除/撤回则共享即时失效，数据不复制 |
| D3 | 检索默认范围 | **我的私有 + 团队共享**（可在参数中收窄为仅私有 / 仅共享） |
| D4 | V1 文档来源 | 文本/Markdown 手动录入 + Agent 写入 + **文件上传解析**（txt/md/pdf/docx）；URL 抓取放 V2 |
| D5 | 原型交付 | 设计文档 + HTML 可点击界面原型，确认后再开发 |

### 2.2 默认假设（未逐条确认，按合理默认设计，可调整）

| 编号 | 假设项 | 默认取值 |
|---|---|---|
| A1 | 团队模型 | 单团队（全平台一个团队），第一个注册用户为管理员；不做多团队 |
| A2 | 用户注册 | ~~自助注册（用户名 + 密码）~~ 已下线：正式入口为钉钉扫码（可选功能，配置应用凭证后启用；未匹配自动建号），演示入口为白名单内的演示账号（见 A3）；`users.disabled_at` 非空的账号在 REST 与 MCP 认证时一律拒绝，但仓库内没有禁用/启用用户的管理接口 |
| A3 | Web 端认证 | 钉钉扫码 → JWT（24h）；演示通道 `/auth/demo/login` 为白名单内的演示账号免凭证签发（默认 zhangsan，可切换，名册见 `server/services/demo_accounts.py`）；MCP 密钥在"个人中心"自助生成/吊销（authCode 三步换工号，工号=用户名直配，未匹配自动建号 member，事件复用 register/login 加 `via=dingtalk`） |
| A4 | API Key | 每人可创建多个（备注用途，如"Claude Desktop"）；只存 SHA-256 哈希，明文仅创建时展示一次 |
| A5 | 文档组织 | 标签（自由标签，多标签），不做文件夹/目录树 |
| A6 | 文档版本 | 不做历史版本，仅保留 created_at / updated_at |
| A7 | 删除语义 | 硬删除 + 前端二次确认；删除已贡献文档时级联撤回贡献 |
| A8 | 检索方式 | 混合检索：向量 + 关键词 FTS5 双路召回，RRF 分数融合；向量路不可用时进程内降级为纯关键词 |
| A9 | 全局看板权限 | 全员可见（团队内部工具）；管理员额外可见成员管理（V2） |
| A10 | 统计粒度 | 事件表埋点，趋势按日聚合，默认窗口近 30 天 |
| A11 | 部署形态 | 单机；Docker 镜像（仓库根 `Dockerfile`）+ Kubernetes 清单（`docs/deploy/k8s/`），也支持 Windows 本地直接运行 |
| A12 | 多端预留 | REST API 优先，Web 只是客户端之一；PC/安卓端 V2 再做 |
| A13 | 协作扩展 | 项目多对多分享（projects/project_members/doc_shares，owner 恒在、解散级联成员与分享、文档保留）；"全体公开"沿用引用式贡献（contributions）不动；点赞唯一约束（doc_likes UNIQUE(doc_id,user_id)，可赞可取消、接口幂等）；用户搜索仅本系统注册用户（users 表，NOCASE 模糊，字段白名单 username/display_name/post） |

## 3. 总体架构

```mermaid
flowchart LR
    subgraph 客户端
        W[Web 浏览器<br/>Vue3 SPA]
        A[AI Agent<br/>Claude / Cursor / CodeX]
    end
    subgraph 服务端[PersonalKB Server · FastAPI 单进程]
        REST[REST API<br/>/api/*]
        MCP[MCP Server<br/>/mcp · Streamable HTTP]
        AUTH[认证层<br/>JWT / API Key]
        CORE[核心服务<br/>文档/检索/贡献/项目/成长/统计]
        EMB[嵌入服务<br/>bge-small-zh-v1.5]
        PARSE[文件解析<br/>txt/md/pdf/docx]
    end
    DB[(SQLite<br/>业务表 + FTS5<br/>+ sqlite-vec 向量)]
    W -- HTTPS + JWT --> REST
    A -- HTTPS + Bearer API Key --> MCP
    REST --> AUTH --> CORE
    MCP --> AUTH
    CORE --> EMB
    CORE --> PARSE
    CORE --> DB
    EMB --> DB
```

要点：
- **单进程单体服务**：REST API 与 MCP Server 同进程、同数据层，行为永远一致；
- **SQLite 单文件**承载全部存储（元数据 + 全文索引 + 向量），零运维，单机即可部署；
- 嵌入模型进程内加载（CPU 推理），启动时预热；优先加载仓库内预置模型目录（`build-assets/`），未预置时首次运行自动下载；
- 同进程托管前端构建产物 `web/dist`：存在则根路径返回 SPA 页面，缺失则跳转 `/docs`。

## 4. 技术选型

| 层 | 选型 | 理由 |
|---|---|---|
| 后端框架 | Python 3.12 + FastAPI | 自带 OpenAPI 文档；MCP 官方 Python SDK（`mcp`）。REST 端点与 MCP 工具均为同步 `def`，仅应用生命周期、异常处理器与 MCP 中间件为 async |
| MCP 协议 | Streamable HTTP（`/mcp`） | 已确认 D1；官方 SDK 提供传输实现 |
| 数据库 | SQLite + WAL | 零运维单文件；并发读写满足小团队 |
| 数据访问 | SQLModel | 业务表的唯一 schema 来源；FTS5 / vec0 虚表由 `server/db/session.py` 以原生 DDL 创建 |
| 向量索引 | sqlite-vec（vec0 虚表） | 与业务库同库，无需独立向量服务 |
| 关键词检索 | SQLite FTS5（中文按 bigram 分词） | 混合检索的关键词路 |
| 嵌入模型 | BAAI/**bge-small-zh-v1.5**（512 维，~95MB） | 轻量、中文效果好、CPU 可跑；备选 bge-base-zh-v1.5（效果↑速度↓） |
| 文件解析 | python-docx / pypdf | docx / pdf 文本抽取（V1 纯文本抽取，不做 OCR） |
| 前端 | Vue 3 + Vite + Ant Design Vue 4 | 快速出管理界面（Pinia、Vue Router、marked + DOMPurify，图表为自绘 SVG） |
| 认证 | JWT（Web）+ API Key SHA-256（MCP） | 双通道，见 §9 |
| 部署 | Dockerfile（仓库根）+ Kubernetes 清单（`docs/deploy/k8s/`） | 单副本 + PVC 持久化，见 `docs/DEPLOY_K8S.md`；也支持 Windows 本地直接运行 |

Python 版本依据：根 README 与 `server/README.md` 均写 3.12，`Dockerfile` 为 `python:3.12-slim`，`requirements.txt` 的 torch wheel 覆盖 cp311 / cp312。

## 5. 数据模型（SQLite）

业务表 12 张：users · api_keys · documents · contributions · chunks · events · projects · project_members · doc_shares · doc_likes · point_ledger · medal_unlocks；虚表 2 张：chunks_fts · chunks_vec。业务表定义在 `server/db/models.py`（外键均 `ON DELETE CASCADE`），虚表由 `server/db/session.py::init_db` 以原生 DDL 创建。

| 表 | 字段 | 说明 |
|---|---|---|
| `users` | id PK · username UNIQUE(NOCASE) · password_hash(bcrypt) · display_name · role(admin/member) · post NULL(岗位) · created_at · disabled_at NULL | A1/A2 |
| `api_keys` | id PK · user_id FK · name · key_prefix(前 12 字符) · key_hash(SHA-256, UNIQUE) · created_at · last_used_at NULL · revoked_at NULL | 吊销 = 填 revoked_at，不物理删 |
| `documents` | id PK · owner_id FK · title · content · content_type(markdown/text/pdf/docx) · source(manual/upload/agent) · tags(JSON 数组) · summary · chunk_count · created_at · updated_at | 索引：owner_id, updated_at |
| `contributions` | id PK · doc_id FK **ON DELETE CASCADE** · owner_id FK · shared_at；UNIQUE(doc_id) | 引用式核心：一文档最多一条贡献记录；删文档自动级联消失 |
| `chunks` | id PK(=rowid) · doc_id FK ON DELETE CASCADE · seq · text；索引 (doc_id, seq) | 与 chunks_vec 同 id |
| `events` | id PK · user_id NULL · type · doc_id NULL · detail(JSON) · created_at；索引 (type,created_at)、(user_id,created_at) | type 白名单 19 种，见 `server/services/events.py` |
| `projects` | id PK · name · description NULL · owner_id FK · created_at | A13 |
| `project_members` | id PK · project_id FK · user_id FK · added_by FK · joined_at；UNIQUE(project_id, user_id) | owner 建项目时自动入组，不可退出 / 被移除 |
| `doc_shares` | id PK · doc_id FK · project_id FK · shared_by FK · shared_at；UNIQUE(doc_id, project_id) | 引用式：一文档在一项目最多一条 |
| `doc_likes` | id PK · doc_id FK · user_id FK · created_at；UNIQUE(doc_id, user_id) | 一人一文档最多一条，可赞可取消 |
| `point_ledger` | id PK · user_id FK · rule · points · doc_id FK NULL · created_at | 知识分流水，只增不减；rule 见 `server/services/growth.py` |
| `medal_unlocks` | id PK · user_id FK · medal_key · unlocked_at；UNIQUE(user_id, medal_key) | 只记勋章首次达成时间 |
| `chunks_fts`（虚表） | FTS5：text · doc_id UNINDEXED · chunk_id UNINDEXED，tokenize=unicode61 | 关键词路；text 存 bigram 预处理后的串 |
| `chunks_vec`（虚表） | vec0 虚表：embedding float[512]（维度取 `KB_EMBED_DIM`），rowid = chunks.id | 向量路；sqlite-vec 未加载时不建表 |

**隔离与可见性规则（服务端强制，永不信任客户端参数）**：
- 任何读写都以"认证所得 user_id"为锚点：文档可见 = `documents.owner_id = 当前用户` 或 `contributions.doc_id = documents.id`（团队共享）或文档已分享到当前用户所在项目（`doc_shares` × `project_members`）；项目可见 = 当前用户是项目成员；
- update / delete / contribute / revoke / 分享到项目 仅文档 owner 可执行；撤销项目分享 = 文档 owner 或项目 owner；点赞可见即可；项目的修改 / 解散 / 拉人 / 移除成员仅项目 owner 可执行（服务端校验，可见但无权返回 403）；
- 接口入参模型不含 user_id / owner_id 字段，身份只取自认证结果。

## 6. 文档处理管道

```text
输入(Web 手动/Agent 写入/文件上传)
  → 归一化为 {title, content(markdown/text), tags, source}
  → 文件上传: 扩展名白名单(txt/md/markdown/pdf/docx, ≤10MB); pdf→pypdf 抽取, docx→python-docx, 文本按 utf-8 / gbk 解码; 文件名作默认标题
  → 分块 chunking:
      markdown: 先按行首标题(#~######)切段, 段内按句子滑窗; 纯文本及 pdf/docx 抽取文本: 直接滑窗
      目标块长 ~350 字, 重叠 ~50 字, 单块硬上限 500 字
  → 逐块嵌入(bge-small-zh-v1.5, 512 维) → chunks + chunks_fts(bigram 串) + chunks_vec(向量不可用时跳过)
  → summary 字段: 正文前 120 字(不调用 LLM)
更新(content 变更) → 清除该文档旧块与索引 → 重新分块嵌入(幂等重建)
删除 → 显式清索引(chunks/chunks_fts/chunks_vec) → 删文档行(contributions/doc_shares/doc_likes 等由外键级联) + 记事件
```

## 7. 检索设计

- **向量路**：query 嵌入 → chunks_vec KNN（top 20，丢弃距离 ≥1.3 的命中）；
- **关键词路**：chunks_fts MATCH（中文 bigram 预处理，按 rank 取 top 20）；
- **融合**：RRF（`score = Σ 1/(60+rank)`）→ top_k（默认 5，上限 20）；
- **范围过滤**：scope ∈ all(默认, 私有+团队共享+分享到我所在项目) / private / shared，过滤后重排名再融合；
- **降级**：向量路不可用时 `search_mode = keyword`，否则 `hybrid`；
- **返回**：query、scope、search_mode、took_ms、total、items[]（doc_id、title、snippet、score（归一化 0~100 展示）、tags、source、owner_id、owner_name、contributed、updated_at）；归属徽章（私有 / 共享·作者名）由前端按 contributed + owner_name 渲染；
- 事件埋点：`search`，detail 记 query / scope / mode / 命中数 / 耗时 ms；命中文档的作者另记知识分 `searched`（检索者自己的文档不计）。

## 8. 接口设计

### 8.1 REST API（`/api`，`Authorization: Bearer <JWT 或 API Key>`）

除标注「免认证」的接口外均需登录态；路由定义在 `server/api/*.py` 与根目录 `app.py`。

| 方法 & 路径 | 说明 |
|---|---|
| POST `/auth/demo/login` | 演示账号免凭证登录（白名单，默认 zhangsan）→ `{token, user}` |
| GET `/auth/demo/accounts` | 免认证；演示身份列表（username / display_name / post / role） |
| GET `/auth/dingtalk/config` | 免认证；`{enabled, client_id}`，前端据此显示钉钉入口 |
| POST `/auth/dingtalk/login` | `{auth_code}` 三步换工号 → `{token, user}`；工号=用户名，未匹配自动建号 |
| GET/PUT `/me` | 当前用户信息 / 自助维护岗位 `{post}` |
| GET/POST `/keys` · DELETE `/keys/{key_id}` | 密钥列表 / 创建（明文仅返回一次）/ 吊销 |
| GET `/documents?scope=mine\|shared\|all&keyword=&tag=&source=&project_id=&page=&size=` | 文档列表（all=我可见的全部；shared 附 `week_new`） |
| POST `/documents` | 新建（markdown/text） |
| POST `/documents/upload` | 文件上传解析入库（multipart 字段 `file`；txt/md/markdown/pdf/docx，≤10MB） |
| GET/PUT/DELETE `/documents/{id}` | 详情 / 部分更新（content 变更重嵌入）/ 硬删除；写操作仅 owner |
| POST/DELETE `/documents/{id}/contribute` | 贡献 / 撤回贡献 |
| POST/DELETE `/documents/{id}/like` | 点赞 / 取消点赞（幂等） |
| POST `/documents/{id}/shares` · DELETE `/documents/{id}/shares/{project_id}` | 分享到项目 `{project_id}` / 撤销分享 |
| POST `/search` | `{query, scope?, top_k?, tag?}` 混合检索（§7） |
| GET `/stats/me` · `/stats/dashboard?days=30\|90` · `/stats/hot-queries?limit=&days=7\|30` | 个人统计 / 全局看板 / 全局高频检索词 |
| GET `/growth/me` | 成长体系：知识分 / 等级 / 勋章 / 规则表 |
| GET/POST `/projects` | 我创建 + 我加入的项目列表 / 建项目 |
| GET/PUT/DELETE `/projects/{project_id}` | 项目详情（含成员）/ 改名称与描述 / 解散 |
| POST `/projects/{project_id}/members` | `{usernames[]}` 批量拉人 → `{added}` |
| DELETE `/projects/{project_id}/members/me` · `/projects/{project_id}/members/{user_id}` | 退出项目 / 移除成员 |
| GET `/projects/{project_id}/documents` | 项目内已分享文档 |
| GET `/users/search?keyword=&limit=` | 按工号 / 姓名搜索用户 |
| GET `/health` | 免认证；探活 + 向量库体检（恒 200；K8s 探针使用） |

### 8.2 MCP Server（`/mcp`，Streamable HTTP，`Authorization: Bearer kb_sk_…`）

MCP 通道只接受 API Key（`kb_sk_` 前缀），不接受 JWT；无尾斜杠的 `/mcp` 以 307 跳转到 `/mcp/`。业务错误以 `ToolError` 返回，message 为 JSON 文本，错误码与 REST 对齐。

10 个工具（命名 `kb_*`，Agent 侧描述写清"操作的是**当前密钥所有者**的知识库"）：

| 工具 | 参数 | 返回 / 说明 |
|---|---|---|
| `kb_search` | query* · scope(all/private/shared) · top_k(5) · tag | 命中列表（含 doc_id，供后续定位） |
| `kb_add_document` | title* · content*(markdown) · tags[] | doc_id；source 自动记 `agent` |
| `kb_save_conversation` | title* · messages*[{role,content}] · tags[] | doc_id；**把当前对话格式化为 markdown 存入**（role ∈ user/assistant/system） |
| `kb_get_document` | doc_id* | 全文 + 元信息 + 分块数 |
| `kb_update_document` | doc_id* · title? · content? · tags? | content 变更自动重嵌入 |
| `kb_delete_document` | doc_id* | 仅 owner；已贡献则级联撤回 |
| `kb_list_documents` | scope(private/shared) · keyword? · tag? · limit(20) · offset(0) | 列表（doc_id + title + 摘要 + 时间）+ total |
| `kb_contribute_document` | doc_id* | 贡献到团队共享库 |
| `kb_revoke_contribution` | doc_id* | 撤回贡献 |
| `kb_stats` | — | 我的文档数 / 贡献数 / 近 30 天检索次数 |

**典型对话 → 工具映射**：
- "把当前对话存入我的知识库" → `kb_save_conversation`
- "我知识库里有没有讲向量检索的资料" → `kb_search(scope=private)`
- "把刚才那篇笔记贡献给团队" → `kb_contribute_document`
- "删掉我库里关于 XX 的旧笔记" → `kb_search` 取 doc_id → `kb_delete_document`

### 8.3 错误码约定

`400` 参数/格式错误（FastAPI 校验失败由默认的 422 统一映射为 400）· `401` 未认证（JWT 无效/过期、Key 无效/吊销、账号已禁用）· `403` 可见但无权操作（或钉钉账号不在企业通讯录）· `404` 不存在或不可见（不泄露他人资源存在性）· `409` 工号对应用户名冲突 · `413` 文件超限 · `502` 钉钉接口调用失败。响应体统一为 `{"detail": {"code", "message"}}`；`429` 限流未实现（V2）。

## 9. 认证与安全

1. **双通道**：Web = JWT（登录换取）；MCP = API Key（Bearer）。两者都解析为 user_id；REST 走依赖 `get_current_user`（JWT 与 API Key 均可），MCP 走独立认证中间件（仅 API Key，结果写入 contextvar），两处查库逻辑对齐；
2. **Key 安全**：明文 `kb_sk_` + 32 字节随机；库中仅存 SHA-256 与前缀；创建时一次性展示；吊销即时生效（含 last_used_at 更新）；
3. **隔离兜底**：所有查询由服务端拼接 owner / 可见性条件（§5 规则）；接口入参模型不含 owner_id / user_id，身份只取自认证结果；
4. **上传安全**：扩展名白名单（txt/md/markdown/pdf/docx，不做 MIME 双校验）、10MB 上限、解析仅抽文本不执行内容、文件名去路径后作默认标题；
5. **通用**：密码登录已下线（`password_hash` 字段保留，钉钉自动建号时写入随机串的 bcrypt 哈希）、SQL 参数化、CORS 白名单、JWT 默认 24h 过期；仓库内没有 admin 角色专属的管理接口（`role` 目前仅随用户信息返回）。

## 10. 统计与看板

**个人统计页**（`GET /stats/me`）：文档总数、累计检索次数、本月写入、贡献中数量、标签数；近 30 天检索 / 写入日序列（页面只画检索一条）；高频检索词 TOP5；来源构成（手动/上传/Agent）；最近 10 条操作动态。

**全局看板**（`GET /stats/dashboard`，近 30/90 天）：成员数、文档总量、贡献文档数、今日检索数；平台检索趋势；今日检索 TOP5；高频检索词 TOP5；贡献榜（贡献数、被赞数、被检索次数、等级）；获赞文档 TOP5。

**成长体系**（`GET /growth/me`）：知识分流水只增不减，加分规则 7 条（分值与日上限见 `server/services/growth.py`）；等级 7 级；勋章 17 枚（2 枚隐藏彩蛋，未解锁时名称与条件掩码）。

口径：事件类指标由 `events` 表按北京时区（UTC+8）日聚合直接得出，无缓存表；「被检索次数」与等级派生自 `point_ledger`，不按 search 事件的 scope 聚合。

## 11. Web 页面清单（`web/src/router.js`）

| 路由 | 页面（`web/src/views/`） | 关键元素 |
|---|---|---|
| `/login` | 登录（LoginView） | 演示账号一键登录（可切换演示身份）、钉钉扫码跳转；无用户名密码表单 |
| `/search`（`/` 重定向到此） | 智能检索（SearchView） | 检索框、范围三选、全局热词、混合/关键词标识、相关度圆环、关键词高亮片段 |
| `/mykb` | 我的知识库（MyKbView） | 统计卡、新建/上传、筛选（关键词/来源/贡献状态/标签）、文档表 |
| `/editor/new`、`/editor/:id` | 文档编辑器（EditorView） | 标题/标签、编辑·分栏·预览、自动保存、离开前未保存确认 |
| `/team` | 团队共享库（TeamView） | 已贡献文档卡片网格、点赞、加载更多 |
| `/projects` | 项目协作（ProjectsView） | 项目卡片、新建项目、项目抽屉（项目文档 / 成员 / 设置） |
| `/stats` | 数据统计（StatsView） | 指标卡、近 30 天检索折线、来源构成、高频检索词 TOP5、最近动态 |
| `/board` | 全局看板（BoardView） | 近 30/90 天切换、指标卡、平台趋势、今日检索 TOP5、贡献榜、获赞文档 TOP5、高频检索词 |
| `/me` | 个人中心（MeView） | 身份卡（只读）、成长摘要、密钥管理（明文仅显示一次）、MCP 接入指南（地址 + 三客户端配置）、对话示例 |
| `/growth` | 成长体系（GrowthView） | 等级路径、知识分规则表、勋章墙 |
| 未匹配路径 | 404（NotFoundView） | — |

文档详情不是独立页面：以抽屉打开（元信息、Markdown 渲染、点赞；编辑 / 分享 / 取消贡献 / 删除仅 owner 可见）。

## 12. 项目结构（实际，以 `git ls-files` 为准）

```text
personal-kb/
├─ app.py                 # 入口：/api 路由挂载、/mcp 注册、CORS、错误处理、/api/health、SPA 托管
├─ requirements.txt       # 依赖（torch 为 CPU wheel，按 Python 版本/平台 pin）；requirements-dev.txt 测试依赖
├─ pytest.ini             # pytest 配置
├─ Dockerfile             # 两阶段镜像构建（前端构建 + python:3.12-slim 运行时）
├─ server/                # FastAPI 单体（REST + MCP 同进程）
│  ├─ config.py           # 环境变量配置
│  ├─ api/                # REST 路由：auth / keys / documents / search / stats / projects / growth / users
│  ├─ mcp_server/         # MCP 工具定义、API Key 认证中间件、挂载与生命周期
│  ├─ services/           # 领域逻辑：documents / projects / search / chunker / embeddings / growth / stats / security / events / dingtalk / demo_accounts
│  └─ db/                 # models.py（表模型）+ session.py（engine、虚表 DDL）
├─ web/                   # Vue 3 + Ant Design Vue SPA；dist/ 构建产物已入库
├─ tests/                 # pytest（15 个测试文件 + conftest.py）
└─ docs/                  # DESIGN.md、DEPLOY_K8S.md、deploy/k8s/（6 份清单）、scripts/（fetch_model / seed / smoke / rebuild_index）
```

其余顶层文件：`README.md`、`.gitignore`、`.dockerignore`。

## 13. 实际进度

| 阶段 | 内容 | 状态 |
|---|---|---|
| D1–D2 | 骨架、认证、密钥、文档 CRUD、引用式贡献；数据层换 SQLModel ORM | 已交付（2026-11-17） |
| D3 | 分块 + 嵌入 + sqlite-vec + FTS 混合检索（/api/search） | 已交付（2026-11-17） |
| D4 | MCP Server（/mcp）+ 10 个工具 | 已交付（2026-11-17）；域名/IP 访问 /mcp 的 Host 校验修复（2026-11-24） |
| D5 | Web UI 全页面并与后端集成 | 已交付（2026-11-17，Element Plus）；全量迁移 Ant Design Vue（2026-11-23） |
| D6 | 文件上传解析 + 统计接口 + 演示数据 | 已交付（2026-11-17）；演示数据重写（2026-11-27） |
| D7 | 联调与部署：K8s 部署套件、/api/health、钉钉扫码登录（可选）及其联调修复 | 进行中（2026-11-18 ~ 11-23） |
| 增量（初版未排期） | 协作四功能（项目 / 项目分享 / 点赞 / 用户搜索）、成长体系（知识分 / 7 级 / 17 枚勋章）、演示账号可切换 | 已交付（2026-11-22 ~ 11-27） |

## 14. V2 备选（本期不做）

URL 网页抓取入库 · 多团队 · 只读 Key / Key 权限粒度 · 回收站 · 文档版本历史 · LLM 自动摘要打标签（服务端开关）· PC/安卓客户端 · 限流与配额 · 成员管理后台（禁用/启用用户，A9）。

## 15. 开放问题

| # | 问题 | 现状（以代码为准） |
|---|---|---|
| 1 | 全局看板是否需要"仅管理员可见"开关（默认全员可见，A9） | 未做开关，登录即可见（`server/api/stats.py`）；是否加——未定 |
| 2 | 密钥是否需要限制数量/设默认上限（默认不限，A4） | 当前不限（`server/api/keys.py` 创建时无数量校验）；是否设——未定 |
| 3 | 嵌入模型是否需要可配置 | 已有结论：`KB_EMBED_MODEL` / `KB_EMBED_DIM` / `KB_EMBED_BACKEND` 可配（`server/config.py`）；换模型或维度后须跑 `docs/scripts/rebuild_index.py` 全量重建索引 |
| 4 | 部署环境是否有外网（模型获取与 HTTPS 方案） | 已有结论：模型由 `docs/scripts/fetch_model.py` 预下载、构建时 COPY 进镜像（Dockerfile 设 `HF_HUB_OFFLINE=1`），运行期不联网；未预置的新环境首次运行才下载（默认 hf-mirror，`HF_ENDPOINT` 可覆盖）；TLS 由 Ingress 按需启用（`docs/deploy/k8s/05-ingress.yaml` 内有注释示例）；本地运行走 `http://localhost` |
| 5 | 管理员后台（禁用/启用用户） | 仓库内没有对应接口，禁用状态只能直接改库（认证时只读 `disabled_at`）；是否补——未定 |

## 16. 实现对照（2026-11-28 订正）

初版设计（V1.0）与最终实现的差异：

| # | 设计点 | 初版设计（V1.0） | 最终实现 | 依据 |
|---|---|---|---|---|
| 1 | Python 版本 | 3.11 | 3.12 | `Dockerfile`、`requirements.txt` |
| 2 | 并发模型 | 原生 async | REST 端点与 MCP 工具均为同步 `def` | `server/api/*.py`、`server/mcp_server/tools.py` |
| 3 | 前端组件库 | Element Plus（或 Naive UI） | Ant Design Vue 4 | `web/package.json` |
| 4 | 部署 | docker-compose 一键起 | Dockerfile + `docs/deploy/k8s/` 六份清单；另可 Windows 本地直接运行 | `git ls-files`、`Dockerfile` |
| 5 | Web 登录 | 用户名 + 密码 | 钉钉扫码 + 演示账号白名单 | `server/api/auth.py` |
| 6 | 认证链路 | JWT 与 API Key 同一套中间件 | REST 走 `get_current_user`（两者皆可）；MCP 走独立中间件（仅 API Key） | `server/api/deps.py`、`server/mcp_server/auth.py` |
| 7 | 数据模型 | 7 张表 | 12 张业务表 + 2 张虚表 | `server/db/models.py`、`server/db/session.py` |
| 8 | 文档可见性 | owner 或已贡献 | 另含「分享到我所在的项目」 | `server/services/documents.py` |
| 9 | 检索索引 | chunks + chunks_vec | 另建 `chunks_fts`；向量路不可用时降级为纯关键词，`/api/health` 暴露状态 | `server/services/search.py`、`app.py` |
| 10 | 分块上限 | 512 token | 单块硬上限 500 字符 | `server/services/chunker.py` |
| 11 | 检索返回 | 含 `scope_badge` 字段 | 无该字段，归属徽章由前端按 `contributed` + `owner_name` 渲染 | `server/services/search.py`、`web/src/views/SearchView.vue` |
| 12 | 上传安全 | 扩展名 + MIME 双校验 | 仅扩展名白名单 + 10MB 上限 | `server/api/documents.py` |
| 13 | 错误码 | 400/401/403/404/413/429 | 另有 409、502；429 未实现 | `server/api/auth.py`、`server/api/documents.py` |
| 14 | 管理能力 | 管理接口仅 admin；订正前 A2 称管理员可禁用用户 | 无 admin 专属接口，也无禁用用户的接口 | `server/api/*.py`（全部路由） |
| 15 | 嵌入模型加载 | 首次启动自动下载（可预置离线目录） | 优先预置目录 `build-assets/`，未预置才下载；启动时预热 | `server/config.py`、`app.py` |
| 16 | Web 托管 | Web 只是客户端之一 | 后端托管 `web/dist`（已入库） | `app.py`、`web/.gitignore` |
| 17 | 页面 | 8 个页面与原型一一对应 | 11 个视图；文档详情改为抽屉 | `web/src/router.js` |
| 18 | REST 接口 | 11 组 | 36 个业务路由 + `/api/health` | §8.1 |
| 19 | 范围外新增 | — | 项目协作 / 项目分享 / 点赞 / 用户搜索；成长体系（知识分 / 7 级 / 17 枚勋章） | `server/api/projects.py`、`server/services/growth.py` |
| 20 | MCP 工具 | 10 个 `kb_*` | 名称与参数一致；`/mcp` 以 307 跳到 `/mcp/` | `server/mcp_server/tools.py`、`server/mcp_server/app.py` |
| 21 | 里程碑 | 建议 7 天 | D1–D6 于 2026-11-17 提交，其后为部署与增量 | §13 |
