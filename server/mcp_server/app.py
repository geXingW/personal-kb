"""MCP 应用组装：Streamable HTTP 子应用 + 认证 middleware + 生命周期。

挂载方案（mcp 2.x，经实验验证）：
- streamable_http_path="/" 后 mount("/mcp")：客户端 URL 即 http://host:port/mcp；
- mount 不会运行子应用 lifespan，FastAPI lifespan 里必须手动
  session_manager.run()（见 mcp_lifespan，根入口 app.py 调用）；
- mount 必须在 spa_fallback（GET /{full_path:path} catch-all）注册之前完成，
  否则 GET /mcp 会被 SPA 路由吃掉——由 app.py 在正确位置调用 register_mcp 保证。
"""
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from starlette.responses import RedirectResponse
from starlette.routing import Route

from server.config import settings
from server.mcp_server.auth import mcp_auth_middleware
from server.mcp_server.tools import mcp_server

# streamable_http_path="/"：挂载点 /mcp 即子应用根，无 /mcp/mcp 二级前缀。
# host 取自 KB_HOST（代码默认 127.0.0.1，只监听回环）：SDK 在 host 为回环地址且未显式给
# transport_security 时，会自动开启 DNS 重绑定防护，只放行 Host 为 127.0.0.1:* / localhost:*
# / [::1]:* 的请求。网络监听的部署实例必须把 KB_HOST 设成 0.0.0.0——它既是真实监听地址，
# 也让这里传入非回环值从而关闭 Host 校验；否则经域名或内网 IP 访问 /mcp 会返回 421
# Invalid Host header（本机走 127.0.0.1 测不出来，回归用例见 tests/test_mcp.py）。
# /mcp 每个请求都要求 Bearer API Key，浏览器跨站带不上该头，网络监听下不需要这层 Host 校验。
_streamable_app = mcp_server.streamable_http_app(streamable_http_path="/", host=settings.host)

# MCP 客户端常用 URL http://host:port/mcp（无尾斜杠）。本仓库 starlette 版本里
# Mount("/mcp") 对 "/mcp" 不完整匹配，而 spa_fallback（GET catch-all）的
# partial match 会把它变成 405。显式 307 到 /mcp/（保留 query），注册在
# catch-all 之前即可让无尾斜杠 URL 等价工作（客户端同源自动跟随）。
_MCP_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS", "HEAD"]


async def _mcp_slash_redirect(request: Request) -> RedirectResponse:
    target = "/mcp/" + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(url=target, status_code=307)


def register_mcp(app: FastAPI) -> None:
    """在主应用上注册 MCP：认证 middleware + /mcp 307 兜底 + mount("/mcp")。

    必须在 include_router 之后、spa_fallback 注册之前调用（见模块 docstring）。
    """
    app.middleware("http")(mcp_auth_middleware)
    app.router.routes.append(Route("/mcp", _mcp_slash_redirect, methods=_MCP_METHODS))
    app.mount("/mcp", _streamable_app)


@asynccontextmanager
async def mcp_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """MCP session manager 生命周期（嵌在 FastAPI lifespan 内，app.py 调用）。"""
    async with mcp_server.session_manager.run():
        yield
