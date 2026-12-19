"""数据库会话依赖的作用域守卫（回归：测试环境登录成功后被弹回登录页）。

FastAPI 0.118+ 默认把 yield 依赖的收尾排在响应发出**之后**：客户端拿到 200 时
commit 还没执行，「写完立刻读」读到旧数据，提交失败也无人知晓。修复=所有
get_session 依赖声明为 function 作用域（收尾先于响应发送）。
"""
import httpx
import pytest
from fastapi.routing import APIRoute
from sqlmodel import Session

from server.db.session import get_session
from app import app

pytestmark = pytest.mark.anyio


def _walk(dependant):
    yield dependant
    for sub in dependant.dependencies:
        yield from _walk(sub)


def test_every_get_session_dependency_is_function_scoped():
    offenders = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for dependant in _walk(route.dependant):
            if dependant.call is get_session and dependant.scope != "function":
                offenders.append(route.path)
    assert offenders == [], f"这些路由的 get_session 仍是默认 request 作用域: {offenders}"


async def test_commit_finishes_before_response_is_sent(client, register, monkeypatch):
    """写接口：commit 必须发生在 http.response.start 发出之前。"""
    register("zhangsan")
    order = []
    real_commit = Session.commit

    def spy_commit(self):
        real_commit(self)
        order.append("commit")

    monkeypatch.setattr(Session, "commit", spy_commit)

    async def app_with_send_spy(scope, receive, send):
        async def spy_send(message):
            if message["type"] == "http.response.start":
                order.append("response_start")
            await send(message)

        await app(scope, receive, spy_send)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_with_send_spy), base_url="http://test"
    ) as hc:
        r = await hc.post("/api/auth/demo/login")
    assert r.status_code == 200, r.text
    assert order.count("commit") == 1, order
    assert order.index("commit") < order.index("response_start"), order
