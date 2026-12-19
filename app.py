"""PersonalKB 服务入口：REST API（/api）+ Web 前端静态托管（SPA）。

MCP Server（/mcp，Streamable HTTP）于 D4 里程碑挂载，与本应用同进程同数据层。
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from server.api import auth, documents, growth, keys, projects, search, stats, users
from server.config import settings
from server.services.errors import DomainError
from server.services.search import vector_status
from server.db.session import get_session, init_db
from server.mcp_server import mcp_lifespan, register_mcp

# 前端构建产物（D5 交付；并行开发中目录可能尚不存在，托管逻辑须容忍缺失）
# app.py 位于仓库根，web/dist 即同级目录（勿随本文件移动再改层级）
WEB_DIST = Path(__file__).resolve().parent / "web" / "dist"
_INDEX_HTML = WEB_DIST / "index.html"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()  # 幂等：schema 全部 CREATE IF NOT EXISTS

    # 嵌入模型预热（懒加载单例，真实模型 CPU 加载数秒）：
    # 不预热则首个触发嵌入的请求要等加载，可能超过 MCP 客户端超时；
    # 赶在加载完成前的请求会在单例锁上排队，不会重复加载。
    import asyncio

    from server.services.embeddings import get_embedder

    preheat = asyncio.create_task(asyncio.to_thread(get_embedder))

    async with mcp_lifespan(app):  # MCP session manager（mount 不跑子应用 lifespan，须手动）
        yield
        preheat.cancel()


app = FastAPI(title="PersonalKB API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def _validation_to_400(request: Request, exc: RequestValidationError):
    """参数/格式错误统一 400（设计文档 §8.3；覆盖 FastAPI 默认的 422）。"""
    errors = [
        {
            "loc": [str(x) for x in e.get("loc", [])],
            "message": e.get("msg", ""),
            "type": e.get("type", ""),
        }
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=400,
        content={"detail": {"code": "invalid_params", "message": "请求参数或格式错误", "errors": errors}},
    )


@app.exception_handler(DomainError)
async def _domain_to_api(request: Request, exc: DomainError):
    """services 领域服务的业务失败统一转 API 错误结构（与 api_error 渲染一致，§8.3）。"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": {"code": exc.code, "message": exc.message}},
    )


@app.get("/api/health", tags=["meta"])
def health(session: Session = Depends(get_session, scope="function")):
    """探活 + 向量库状态体检（vector_status 会对 chunks_vec 真发一次 KNN 探测）。

    恒 200：startup/liveness/readiness 探针都打本接口（docs/deploy/k8s），
    而向量降级是设计内支持的状态，非 200 只会引发重启循环（重启修不好
    未安装的扩展）；状态细节全在 vector 字段（mounted=挂载，operational=运行）。
    """
    return {"status": "ok", "service": "personalkb", "vector": vector_status(session)}


@app.get("/", include_in_schema=False)
def root():
    """有前端构建产物时返回首页，否则跳到交互式 API 文档（维持旧行为）。"""
    if _INDEX_HTML.is_file():
        return FileResponse(_INDEX_HTML)
    return RedirectResponse(url="/docs")


app.include_router(auth.router, prefix="/api")
app.include_router(keys.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(search.router, prefix="/api")
app.include_router(stats.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(growth.router, prefix="/api")
app.include_router(users.router, prefix="/api")

# MCP Server（/mcp，Streamable HTTP，D4）：挂载须在下方 spa_fallback（catch-all）
# 注册之前，否则 GET /mcp 会被 SPA 路由吃掉
register_mcp(app)

# 前端静态资源目录（vite 构建产物）存在才挂载
if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str):
    """SPA catch-all：必须在所有 include_router 之后注册，保证 /api 路由优先匹配。

    - api/ 前缀的未匹配路径 → 404 JSON（不落到前端页面）；
    - 命中 web/dist 内的真实文件 → 直出（限制在 dist 目录内，防路径穿越）；
    - 其余路径 → index.html（SPA 前端路由）；dist 缺失时退回默认 404。
    """
    if full_path == "api" or full_path.startswith("api/"):
        return JSONResponse(
            status_code=404,
            content={"detail": {"code": "not_found", "message": "接口不存在"}},
        )
    if full_path:
        candidate = (WEB_DIST / full_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(WEB_DIST.resolve()):
            return FileResponse(candidate)
    if _INDEX_HTML.is_file():
        return FileResponse(_INDEX_HTML)
    return JSONResponse(status_code=404, content={"detail": "Not Found"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host=settings.host, port=settings.port)
