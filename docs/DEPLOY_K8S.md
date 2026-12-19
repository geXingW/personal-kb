# PersonalKB K8s 部署文档

> 面向运维。目标：把 PersonalKB（单进程单体：REST API + MCP Server + Web 前端托管）部署到 Kubernetes 集群，对外暴露一个 HTTP 域名。

## 1. 部署形态总览

```
                    ┌─────────────────────────────────────┐
 Ingress (nginx)    │ Namespace: personalkb               │
 ─────────────────► │ Deployment: personalkb (replicas=1) │
 kb.example.com     │  ├─ REST API   /api/*               │
                    │  ├─ MCP Server /mcp (Streamable HTTP)│
                    │  ├─ Web 前端   / (SPA 静态托管)      │
                    │  └─ 嵌入模型 bge-small-zh-v1.5(CPU)  │
                    │ PVC: personalkb-data → /app/data     │
                    │  └─ SQLite 单文件（全部持久化数据）   │
                    └─────────────────────────────────────┘
```

| 项目 | 值 |
|---|---|
| 组件 | **1 个 Deployment + 1 个 PVC**，无数据库/中间件等外部依赖 |
| 副本数 | **必须 1**（SQLite 单写者，见 §9 约束） |
| 容器端口 | 8000（Service 80 → 8000） |
| 数据 | SQLite 单文件 + WAL，全部在 PVC `/app/data` |
| 嵌入模型 | 已预置进镜像（~96MB，随构建上下文 COPY 进镜像，构建**零 HF 联网**），运行时**零外联** |
| 健康检查 | `GET /api/health` |
| 预期镜像体积 | 约 2.5~3GB（内含 CPU 版 torch 运行时） |
| 资源建议 | requests 250m/1Gi，limits 1 核/2Gi（CPU 推理足够） |

## 2. 前置条件

- K8s ≥ 1.24，默认 StorageClass 可用（PVC 自动绑 PV）
- 已安装 ingress-nginx（或自行改用 NodePort / LoadBalancer，见 §5）
- 有可用的镜像仓库（Harbor / 云厂商registry 等），下文以 `registry.example.com/personalkb` 代替
- 构建机装有 Docker（构建前端需要能访问 npm 源，安装依赖需要 PyPI，Dockerfile 内已配置国内镜像加速（海外环境可自行改回官方源）；**模型不联网下载**，由 `build-assets/` 预置提供，见 §4 第 0 步）

## 3. 快速开始（TL;DR）

```bash
# ① 预下载嵌入模型（新环境一次性，幂等；CI 配 build-assets/ 缓存）+ 构建并推送镜像
python -X utf8 docs/scripts/fetch_model.py
docker build -t registry.example.com/personalkb/personalkb:0.1.0 .
docker push registry.example.com/personalkb/personalkb:0.1.0

# ② 改两处占位符：03-deployment.yaml 的 image、05-ingress.yaml 的 host
#    生成 Secret：openssl rand -hex 32 → 填入 01-secret.yaml 的 KB_JWT_SECRET

# ③ 一键部署
kubectl apply -f docs/deploy/k8s/

# ④ 等就绪（首次拉镜像 + 模型加载，约 1~2 分钟）
kubectl -n personalkb rollout status deploy/personalkb

# ⑤ 验证
curl http://kb.example.com/api/health        # {"status":"ok","service":"personalkb","vector":{"mounted":true,"operational":true,...}}
kubectl -n personalkb logs deploy/personalkb | grep -c "嵌入模型加载失败"   # 必须为 0（见 §6）
```

## 4. 构建镜像

Dockerfile 在仓库根目录，两阶段构建：

| 阶段 | 基础镜像 | 产物 |
|---|---|---|
| 1 前端 | node:20-alpine | `web/dist`（SPA 静态文件；仓库里虽已入库，镜像内仍由此阶段从源码重新构建） |
| 2 运行时 | python:3.12-slim | 依赖 + 嵌入模型 + 应用代码，非 root（uid 1000）运行 |

两个刻意的设计，请勿"优化"掉：

1. **CPU 版 torch 收敛在 `requirements.txt` 内**（直接 pin pytorch 官方 R2 CDN 的 wheel URL + sha256，按 python 版本/平台 marker 分发）：sentence-transformers 隐式依赖 torch，不 pin 的话 pip 从主源取最高版本、拉到 CUDA 完整版（wheel 539MB，镜像体积 +4GB）。写在 requirements 里对任何构建系统生效，不依赖本 Dockerfile。**刻意不用 `--extra-index-url`**：pip 对两个源都有的包无优先级，会把 numpy/jinja2 等通用依赖也解析到 download.pytorch.org，而该域在部分网络环境下极慢、容易 ReadTimeout；pytorch 全部 wheel 实际托管在 R2 CDN（download-r2.pytorch.org，实测 5MB/s+），直接 pin 其 URL 即全程绕开慢域名。升级 torch 到 https://download.pytorch.org/whl/cpu/torch/ 查新版本，同步替换四条 URL 与哈希。
2. **嵌入模型随构建上下文 COPY 预置**（第 0 步预下载到 `build-assets/`，不进 git）：应用启动时若模型加载失败会**静默降级**为纯关键词检索（服务健康检查照样 ok）。预置进镜像后构建、运行全程零模型下载，从根本上消除该风险；这也是不把模型放 PVC 运行时下载的原因。

```bash
# 0) 预下载嵌入模型到 build-assets/（幂等：文件齐全即跳过，新环境/CI 首次必跑）
#    走 hf-mirror；网络受限时可用 HTTPS_PROXY=http://<代理地址>:<代理端口>
python -X utf8 docs/scripts/fetch_model.py

# 常规构建
docker build -t registry.example.com/personalkb/personalkb:0.1.0 .

# 构建机网络受限（pypi/npm 不可直连；模型已本地化，构建无需访问 HF）时挂代理
docker build \
  --build-arg HTTPS_PROXY=http://<代理地址>:<代理端口> \
  --build-arg HTTP_PROXY=http://<代理地址>:<代理端口> \
  -t registry.example.com/personalkb/personalkb:0.1.0 .

docker push registry.example.com/personalkb/personalkb:0.1.0
```

> **CI（干净环境）流水线建议**：CI 每次构建丢失 Docker 层缓存，务必把 `build-assets/`
> 配成 CI 缓存（key 用模型名，如 `bge-small-zh-v1.5`），步骤：恢复缓存 →
> `python -X utf8 docs/scripts/fetch_model.py`（缓存命中时秒过）→ `docker build` → push。
> pypi/npm 依赖同理建议启用构建缓存（buildx `--cache-from/--cache-to type=registry`，
> key 取 `requirements.txt` / `package-lock.json` 的 hash），否则每次构建重拉全部依赖。
>
> **离线交接（构建机不能访问 hf-mirror）**：模型可由开发机跑完第 0 步后打包
> `build-assets/`（约 96MB）传给构建机，解压到**仓库根目录**（路径须与 Dockerfile
> 的 COPY 一致：`build-assets/models/bge-small-zh-v1.5/`），第 0 步即可跳过。
> 完整性校验：构建机上再跑一次 `python3 docs/scripts/fetch_model.py`，
> 输出"已就绪…跳过下载"即文件齐全（该校验路径不联网，仅需 python3，无需装依赖）。

## 5. 部署

### 5.1 必改项（共 3 处）

| 文件 | 位置 | 内容 |
|---|---|---|
| `docs/deploy/k8s/03-deployment.yaml` | `image:` | 实际镜像地址与 tag |
| `docs/deploy/k8s/05-ingress.yaml` | `host:` | 实际域名（DNS 需指向集群入口） |
| `docs/deploy/k8s/01-secret.yaml` | `KB_JWT_SECRET` | `openssl rand -hex 32` 生成；**不设则 Pod 重启后所有用户登录态失效**（数据不受影响） |

钉钉扫码登录是可选功能，默认关闭：需要时在 `01-secret.yaml` 里补上 `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET`（Deployment 通过 `envFrom` 整体注入），并在钉钉开放平台完成 §6 末尾所列设置。

### 5.2 部署与暴露

```bash
kubectl apply -f docs/deploy/k8s/
kubectl -n personalkb rollout status deploy/personalkb
```

- 默认走 ingress-nginx。集群没有 Ingress 时，可把 `04-service.yaml` 改为 `type: NodePort`（或 LoadBalancer）直暴露 8000 端口，Ingress 的三条注解（超时/缓冲/上传体积）在直连场景不需要。
- Ingress 注解**不可删**：MCP 走 SSE 长连接（超时/缓冲），文件上传上限 10MB（body-size）。TLS 配置见 `05-ingress.yaml` 内注释。

### 5.3 部署后验证（按序执行）

```bash
# 1) 健康检查（含向量库体检：mounted=sqlite-vec 已挂载，operational=KNN 探测可查）
curl http://kb.example.com/api/health
# → {"status":"ok","service":"personalkb","vector":{"extension_loaded":true,"table_exists":true,
#     "mounted":true,"embedding_backend":"real","degraded":false,"operational":true,
#     "probe_error":null,"search_mode":"hybrid"}}
# 注意：接口恒 200（探活语义），降级与否要看 vector 字段，不能只看状态码

# 2) ★ 确认语义检索没有降级（本应用特有，必查）
#    首选：看上一步 vector 字段——search_mode 须为 "hybrid"；
#    embedding_backend 为 "off" = 模型加载失败已降级为纯关键词检索（服务"看起来正常"但语义检索失效），
#    多为 build-assets/ 模型文件不完整 → 重跑 fetch_model.py 后重建镜像；
#    operational 为 false 且 probe_error 非空 = 向量库查询异常（如换模型未重建导致维度不符）。
#    辅助：日志交叉确认
kubectl -n personalkb logs deploy/personalkb | grep "嵌入模型加载失败"
# 正常应无输出

# 3) Web 页面：浏览器打开 http://kb.example.com，一键登录演示账号（配置了钉钉凭证后另有钉钉扫码）、新建文档、执行一次检索
#    钉钉入口是否出现由下面的配置接口决定（未配置凭证时 enabled=false，属正常）：
curl -s http://kb.example.com/api/auth/dingtalk/config
# → {"enabled":false,"client_id":""}（未配置钉钉）或 {"enabled":true,"client_id":"ding..."}（已配置）

# 4) Agent 接入（MCP）：Web「个人中心」创建 API Key（kb_sk_ 前缀），配置
#    url: http://kb.example.com/mcp，header: Authorization: Bearer kb_sk_xxx
#    不依赖 Agent 客户端的自检（必须用域名请求；本机走 127.0.0.1 测不出 Host 问题）：
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://kb.example.com/mcp/ \
  -H "Authorization: Bearer kb_sk_xxx" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'
# → 200（401 = Key 无效；421 Invalid Host header = 镜像为旧版本，见 §8）

# 5)（可选）全链路冒烟：在装有项目 Python 环境的开发机上执行（运维可跳过，以 2~4 步为准）
python -X utf8 docs/scripts/smoke.py http://kb.example.com

# 6)（可选，演示用）预置演示数据（幂等，--reset 清空重建）
kubectl -n personalkb exec deploy/personalkb -- python -X utf8 scripts/seed.py
```

## 6. 配置项

容器内已内置合理默认值，**仅需设置 `KB_JWT_SECRET`**（已在 Secret 中）。其余按需覆盖（Deployment 里追加 env）：

| 变量 | 默认值（容器内） | 说明 |
|---|---|---|
| `KB_DB_PATH` | `/app/data/personalkb.db` | **不要改**，即 PVC 挂载点 |
| `KB_HOST` / `KB_PORT` | `0.0.0.0` / `8000`（镜像 Dockerfile 里设的） | **不要删**。代码默认 `127.0.0.1` 只监听回环；设成 `0.0.0.0` 既是绑定到容器网卡，也让 MCP 放行经域名 / 内网 IP 的请求 |
| `KB_JWT_SECRET` | 无（必设） | JWT 签名密钥 |
| `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET` | 空 | 钉钉扫码登录（可选）：两项都设置才启用；建议放 Secret，不要写进代码或提交到仓库 |
| `KB_JWT_EXPIRE_HOURS` | `24` | 登录态有效期 |
| `KB_CORS_ORIGINS` | `http://localhost:5173,...` | 前端由本服务同源托管，**通常无需设置**；仅独立域名的前端跨域调用时配置 |
| `KB_BCRYPT_ROUNDS` | `12` | 密码哈希轮数，不建议动 |
| `KB_EMBED_BACKEND` | `auto` | `off`=禁用语义检索。**不要设**，见 §9 |
| `KB_EMBED_MODEL` / `KB_EMBED_DIM` | 容器内为本地路径 `/app/models/bge-small-zh-v1.5` / 512 | 镜像只预置了该模型；更换需改 `fetch_model.py` 默认模型重跑预下载、重建镜像并重建索引（见 §7.4） |

**钉钉扫码登录（可选）**：通过环境变量 `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET` 提供企业内部应用凭证，两项齐全才启用；未配置时登录页只有演示账号入口。凭证只放环境变量 / Secret，不要写进代码或提交到仓库。启用后须在钉钉开放平台完成：

1. 回调域名配为 Ingress 域名（回跳 `<域名>/login`；localhost 钉钉后台通常不放行，联调用测试域名）；
2. 开通代码调用的两个接口权限（`contact/users/me`、`topapi/user/getbyunionid`）；
3. 服务器出口 IP 白名单放行集群出口 IP（否则换工号一步被拒）；
4. Pod 出口可访问 `api.dingtalk.com` / `oapi.dingtalk.com`。

## 7. 日常运维

### 7.1 升级发布

```bash
kubectl -n personalkb set image deploy/personalkb personalkb=registry.example.com/personalkb/personalkb:<新tag>
kubectl -n personalkb rollout status deploy/personalkb
```

策略为 **Recreate**：先杀旧 Pod 再起新 Pod，升级期间**秒级停机**，这是 SQLite 单卷的必然取舍，属预期行为。

### 7.2 备份与恢复

> SQLite 处于 WAL 模式，**禁止直接 `kubectl cp` 数据库文件**（可能拷到不一致的中间态）。必须用 sqlite3 一致性备份：

```bash
# 备份（先在 PVC 上生成一致性快照，再拷出）
kubectl -n personalkb exec deploy/personalkb -- \
  sqlite3 /app/data/personalkb.db ".backup '/app/data/backup.db'"
kubectl -n personalkb cp deploy/personalkb:/app/data/backup.db ./personalkb-$(date +%F).db

# 恢复（停服 → 临时 Pod 挂 PVC 写入 → 起服）
kubectl -n personalkb scale deploy/personalkb --replicas=0
kubectl -n personalkb run restore --rm -i --restart=Never --image=busybox \
  --overrides='{"spec":{"volumes":[{"name":"data","persistentVolumeClaim":{"claimName":"personalkb-data"}}],"containers":[{"name":"restore","image":"busybox","stdin":true,"volumeMounts":[{"name":"data","mountPath":"/app/data"}]}]}}' \
  -- sh -c 'cat > /app/data/personalkb.db && ls -l /app/data/' \
  < ./personalkb-2026-11-18.db
kubectl -n personalkb scale deploy/personalkb --replicas=1
```

> 恢复写入时同步删除同目录残留的 `personalkb.db-wal` / `personalkb.db-shm`（若备份前未正常停服）：在上面临时 Pod 的 `sh -c` 里追加 `&& rm -f /app/data/personalkb.db-wal /app/data/personalkb.db-shm`。

备份建议：每日定时（CronJob 执行上述 `.backup` 后推对象存储 / 备份机）。数据量小（文本知识库，通常 <1GB），全量备份秒级完成。

### 7.3 日志

```bash
kubectl -n personalkb logs -f deploy/personalkb --tail=200
```

关注两类运维日志（均带 `[personalkb]` 前缀）：
- `嵌入模型加载失败…降级为关键词检索` → 语义检索失效（§5.3 第 2 步）
- `sqlite-vec 加载失败` → 向量检索降级（镜像问题，重新构建）

### 7.4 数据迁移 / 索引重建

- **跨集群迁移** = 备份（§7.2）+ 新集群部署（§5）+ 恢复（§7.2），三步完成。
- 更换嵌入模型（`KB_EMBED_MODEL`）后需全量重建检索索引：
  ```bash
  kubectl -n personalkb exec deploy/personalkb -- python -X utf8 scripts/rebuild_index.py
  ```

## 8. 常见故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 检索"能搜到但语义差"、日志有降级警告 | `build-assets/` 模型文件缺失/不完整，或 `KB_EMBED_MODEL` 被改错，运行时已静默降级 | 重跑 `fetch_model.py` 后重建镜像、重新部署 |
| Agent/MCP 会话约 60s 必断 | Ingress 缺 `proxy-read-timeout` 注解 | 补齐 `05-ingress.yaml` 四条注解后 `kubectl apply` |
| Agent 连不上 MCP：`POST <域名>/mcp/` 返回 `421 Invalid Host header` | MCP SDK 在监听地址为回环（`127.0.0.1` / `localhost`）时自动开启 DNS 重绑定防护，只放行回环 Host。两种成因：旧镜像没把真实监听地址传给 SDK；或新版本里 `KB_HOST` 没设成 `0.0.0.0`（代码默认 `127.0.0.1`，镜像里已设，换了启动方式 / 基础镜像时容易丢）。本机走 127.0.0.1 测不出来 | 确认容器内 `KB_HOST=0.0.0.0`（镜像自带；Deployment 可显式覆盖）后重新部署；再按 §5.3 第 4 步的 curl 用域名自检 |
| 上传文件报 413 | Ingress 默认 body 上限 1m | 同上，`proxy-body-size: 16m` |
| Pod 起不来，日志 `attempt to write a readonly database` 或 permission denied | PVC 对 uid 1000 不可写 | 确认 Pod securityContext 含 `fsGroup: 1000`（清单已带） |
| 重启后所有用户掉线重新登录 | `KB_JWT_SECRET` 未设置（用了进程随机值） | 在 Secret 里补上固定值并重新部署 |
| 登录页没有钉钉扫码入口，只有「一键进入演示」 | 未配置 `KB_DINGTALK_CLIENT_ID` / `KB_DINGTALK_CLIENT_SECRET`（默认即如此），或页面拉取 `/api/auth/dingtalk/config` 失败 | 不需要钉钉登录可忽略；需要则在 Secret 里补上两个变量后重新部署，`curl <域名>/api/auth/dingtalk/config` 应返回 `enabled:true` |
| 扫码后提示「钉钉接口调用失败」，钉钉返回信息提到 IP 不在白名单 | 应用的服务器出口 IP 白名单未放行集群出口 IP | 钉钉开放平台该应用的「安全设置 → 服务器出口 IP」加入集群出口 IP（或清空白名单） |
| 想扩容副本抗并发 | — | **不可以**。SQLite 单写者，多副本 = 数据损坏。该服务为单团队知识库，单体 + 单副本（1 核 2Gi）支撑几十人量级使用没有压力 |

## 9. 部署约束说明（为什么是单副本）

应用的全部状态集中在一个 SQLite 文件（业务表 + 全文索引 FTS5 + 向量索引 sqlite-vec），架构上就是**单进程单写者**设计：

- 多副本挂同一卷并发写 → 数据库文件损坏；
- 滚动更新（RollingUpdate）期间新旧 Pod 短暂并存 → 同样是双写 → 因此策略必须是 Recreate；
- 这是应用架构决定的安全约束，不是性能瓶颈的妥协。若有规模化需求，需应用层先行改造（外部数据库 + 嵌入服务独立部署），不在本部署范围。

## 附录：交付文件清单

| 文件 | 用途 |
|---|---|
| `Dockerfile` | 镜像构建（两阶段：前端构建 + 运行时含模型预置） |
| `docs/scripts/fetch_model.py` | 构建前预下载嵌入模型到 `build-assets/`（幂等；CI 配缓存） |
| `build-assets/` | 预下载的模型文件（git 忽略，由脚本生成，随构建上下文 COPY 进镜像） |
| `.dockerignore` | 构建上下文裁剪 |
| `docs/deploy/k8s/00-namespace.yaml` | 命名空间 |
| `docs/deploy/k8s/01-secret.yaml` | JWT 密钥【必改】 |
| `docs/deploy/k8s/02-pvc.yaml` | 数据卷 |
| `docs/deploy/k8s/03-deployment.yaml` | 工作负载【必改 image】 |
| `docs/deploy/k8s/04-service.yaml` | Service |
| `docs/deploy/k8s/05-ingress.yaml` | 入口【必改 host】，含 MCP 长连接注解 |
