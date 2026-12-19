"""D4 MCP Server 测试：全走真实 MCP 协议栈（streamable_http_client + ASGITransport）。

架构说明（与 conftest 的配合，经实验验证）：
- conftest 的 autouse clean_db 依赖 session 级 TestClient，其 lifespan 已启动
  MCP session manager（mcp_lifespan）；session_manager.run() 每实例仅允许一次，
  故测试循环内不再手动 lifespan_context，直接以 ASGITransport 发请求即可跨循环工作；
- REST 辅助操作（注册 / 建 Key / 吊销 Key）复用 conftest 的 client fixture；
- 认证头设进注入的 http_client（mcp 2.x 的 streamable_http_client 无 headers 参数）；
- base_url 用回环 host 对应本机接入；非回环 Host（域名 / 内网 IP）另有回归用例
  TestToolListing::test_non_loopback_host_accepted（SDK 的 DNS 重绑定防护曾拦掉这类请求）。
"""
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from server.db.session import get_connection
from app import app

pytestmark = pytest.mark.anyio

BASE = "http://127.0.0.1:1"
MCP_URL = f"{BASE}/mcp"

KB_TOOLS = {
    "kb_search", "kb_add_document", "kb_save_conversation", "kb_get_document",
    "kb_update_document", "kb_delete_document", "kb_list_documents",
    "kb_contribute_document", "kb_revoke_contribution", "kb_stats",
}


# ---------- fixture：全部自包含（不动 conftest） ----------


def _create_key(client, headers, name="Agent"):
    r = client.post("/api/keys", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["key"]


@pytest.fixture
def key_a(client, user_a, auth_a):
    return _create_key(client, auth_a, "A-Agent")


@pytest.fixture
def key_b(client, user_b, auth_b):
    return _create_key(client, auth_b, "B-Agent")


@pytest.fixture
def mcp(client):
    """返回 async 上下文管理器：api_key → 已 initialize 的 ClientSession。"""

    @asynccontextmanager
    async def _mcp(api_key: str):
        hc = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=BASE,
            headers={"Authorization": f"Bearer {api_key}"},  # 2.x：认证头放 http_client
        )
        try:
            async with streamable_http_client(MCP_URL, http_client=hc) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
        finally:
            await hc.aclose()

    return _mcp


# ---------- 解析 helper ----------


def _ok(res) -> dict:
    """成功结果：content[0].text 为 JSON 字符串。"""
    assert not res.is_error, res.content[0].text if res.content else res
    return json.loads(res.content[0].text)


def _err(res) -> dict:
    """业务错误：ToolError → is_error=True，text 形如
    'Error executing tool <name>: {"code": ..., "message": ...}'，剥前缀后解析。"""
    assert res.is_error
    text = res.content[0].text
    assert text.startswith("Error executing tool "), text
    return json.loads(text.split(": ", 1)[1])


async def _call(session, tool: str, args: dict) -> dict:
    return _ok(await session.call_tool(tool, args))


async def _call_err(session, tool: str, args: dict) -> dict:
    return _err(await session.call_tool(tool, args))


# ---------- 1) 认证 ----------


class TestMcpAuth:
    async def test_no_auth_401(self, client):
        """无 Authorization 直接 POST /mcp → 401（不走 MCP 客户端，验证 middleware）。"""
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as hc:
            r = await hc.post(MCP_URL, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "unauthorized"

    async def test_wrong_key_401(self, client):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as hc:
            r = await hc.post(
                MCP_URL,
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                headers={"Authorization": "Bearer kb_sk_forged-key-not-exist"},
            )
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "invalid_api_key"

    async def test_revoked_key_401(self, client, user_a, auth_a):
        data = client.post("/api/keys", json={"name": "待吊销"}, headers=auth_a).json()
        r = client.delete(f"/api/keys/{data['id']}", headers=auth_a)
        assert r.status_code == 200
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as hc:
            r = await hc.post(
                MCP_URL,
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                headers={"Authorization": f"Bearer {data['key']}"},
            )
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "invalid_api_key"


# ---------- 2) initialize + list_tools ----------


class TestToolListing:
    async def test_initialize_and_list_all_ten_tools(self, mcp, key_a):
        async with mcp(key_a) as session:
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert KB_TOOLS <= names
            assert all(n.startswith("kb_") for n in names)

    @pytest.mark.parametrize("origin", ["http://kb.example.com", "http://10.0.0.5:8000"])
    async def test_non_loopback_host_accepted(self, key_a, origin):
        """网络部署（KB_HOST=0.0.0.0，conftest 显式设置）后经域名 / 内网 IP 访问：Host 非回环，
        不得被 SDK 的 DNS 重绑定防护拒绝。

        回归守卫：streamable_http_app 的 host 参数取自 KB_HOST；回环值会让 SDK 自动开启该
        防护、只放行回环 Host——本机走 127.0.0.1 全通，经域名访问 initialize 直接 421
        Invalid Host header（测试环境实测）。URL 用无尾斜杠形态（接入指南的写法）。
        """
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=origin,
            headers={"Authorization": f"Bearer {key_a}"},
        ) as hc:
            async with streamable_http_client(f"{origin}/mcp", http_client=hc) as (read, write):
                async with ClientSession(read, write) as session:
                    result = await session.initialize()
                    tools = await session.list_tools()
        assert result.server_info.name == "PersonalKB"
        assert {t.name for t in tools.tools} == KB_TOOLS


# ---------- 2b) 监听地址：本机默认只监听回环，网络部署须显式设 KB_HOST ----------


class TestListenHost:
    async def test_default_host_is_loopback(self, monkeypatch):
        """不设 KB_HOST 时默认 127.0.0.1：个人知识库按单机自用设计，不应默认暴露到局域网。"""
        from server.config import Settings

        monkeypatch.delenv("KB_HOST", raising=False)
        assert Settings().host == "127.0.0.1"

    async def test_loopback_listen_guards_host_header(self):
        """仅监听回环（代码默认）时 SDK 的 DNS 重绑定防护生效：非回环 Host 一律 421，回环照常可用。

        用回环地址单独组装一个 Streamable HTTP 子应用并在用例内启动它的会话管理器，不经认证
        中间件——Host 校验发生在 SDK 内部，先于任何业务处理。注意 SDK 的 streamable_http_app()
        每次调用都会新建会话管理器并覆盖底层服务器上的引用，所以测完要还原，不影响其它用例。
        """
        from server.mcp_server.tools import mcp_server

        lowlevel = mcp_server._lowlevel_server
        original_manager = lowlevel._session_manager
        sub = mcp_server.streamable_http_app(streamable_http_path="/", host="127.0.0.1")
        manager = lowlevel._session_manager  # 刚被 streamable_http_app() 换成的、尚未启动的新管理器
        cases = [
            ("http://127.0.0.1:8000", 200),
            ("http://localhost:8000", 200),
            ("http://kb.example.com", 421),
            ("http://10.0.0.5:8000", 421),
        ]
        try:
            async with manager.run():
                for request_id, (origin, expected) in enumerate(cases, start=1):
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=sub),
                        base_url=origin,
                        headers={"Accept": "application/json, text/event-stream"},
                    ) as hc:
                        r = await hc.post(
                            "/",
                            json={
                                "jsonrpc": "2.0",
                                "id": request_id,
                                "method": "initialize",
                                "params": {
                                    "protocolVersion": "2025-06-18",
                                    "capabilities": {},
                                    "clientInfo": {"name": "test", "version": "0"},
                                },
                            },
                        )
                    assert r.status_code == expected, f"{origin}: {r.status_code} {r.text[:200]}"
        finally:
            lowlevel._session_manager = original_manager


# ---------- 3) kb_add_document → get / search ----------


class TestAddGetSearch:
    async def test_add_get_search_roundtrip(self, mcp, key_a):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {
                "title": "紫貂电竞显示器",
                "content": "紫貂电竞显示器 240Hz 参数详测与色域校准记录。",
                "tags": ["硬件", "测评"],
            })
            assert doc["source"] == "agent"  # MCP 通道写入自动标记
            assert doc["content_type"] == "markdown"
            assert doc["chunk_count"] >= 1  # D3 reindex 生效
            assert doc["tags"] == ["硬件", "测评"]
            doc_id = doc["id"]

            got = await _call(session, "kb_get_document", {"doc_id": doc_id})
            assert got["content"] == "紫貂电竞显示器 240Hz 参数详测与色域校准记录。"
            assert got["title"] == "紫貂电竞显示器"
            assert got["contributed"] is False

            body = await _call(session, "kb_search", {"query": "紫貂电竞显示器"})
            assert body["total"] >= 1
            assert any(i["doc_id"] == doc_id for i in body["items"])

    async def test_add_validation_errors(self, mcp, key_a):
        async with mcp(key_a) as session:
            err = await _call_err(session, "kb_add_document", {"title": "长" * 201, "content": "x"})
            assert err["code"] == "invalid_params"
            err = await _call_err(session, "kb_add_document", {"title": "t", "content": "x" * 1_000_001})
            assert err["code"] == "invalid_params"


# ---------- 4) kb_save_conversation ----------


class TestSaveConversation:
    async def test_two_turn_conversation_saved_as_markdown(self, mcp, key_a):
        messages = [
            {"role": "user", "content": "帮我总结一下检索增强生成的核心思路"},
            {"role": "assistant", "content": "RAG 的核心是先检索后生成，用向量库召回相关片段。"},
            {"role": "user", "content": "它和微调相比优势在哪"},
            {"role": "assistant", "content": "无需重训模型、知识可实时更新、可溯源。"},
        ]
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_save_conversation", {
                "title": "RAG 问答对话",
                "messages": messages,
            })
            assert doc["title"] == "RAG 问答对话"  # title 传承
            assert doc["source"] == "agent"
            got = await _call(session, "kb_get_document", {"doc_id": doc["id"]})
            assert got["content"].startswith("# RAG 问答对话")
            assert got["content"].count("## 用户") == 2
            assert got["content"].count("## 助手") == 2
            assert "帮我总结一下检索增强生成的核心思路" in got["content"]
            assert "无需重训模型、知识可实时更新、可溯源。" in got["content"]

    async def test_invalid_role_rejected(self, mcp, key_a):
        async with mcp(key_a) as session:
            err = await _call_err(session, "kb_save_conversation", {
                "title": "坏对话",
                "messages": [{"role": "robot", "content": "hi"}],
            })
            assert err["code"] == "invalid_params"


# ---------- 5) 用户隔离与贡献共享 ----------


class TestIsolation:
    async def test_a_private_invisible_to_b_until_contributed(self, mcp, key_a, key_b):
        async with mcp(key_a) as sa:
            doc = await _call(sa, "kb_add_document", {
                "title": "貘无线充电器",
                "content": "貘无线充电器私有拆解笔记。",
            })
            doc_id = doc["id"]

        async with mcp(key_b) as sb:
            # 不可见 → 业务错误（不区分不存在与不可见）
            err = await _call_err(sb, "kb_get_document", {"doc_id": doc_id})
            assert err["code"] == "not_found"
            body = await _call(sb, "kb_search", {"query": "貘无线充电器", "scope": "private"})
            assert body["total"] == 0
            body = await _call(sb, "kb_search", {"query": "貘无线充电器", "scope": "shared"})
            assert body["total"] == 0

        async with mcp(key_a) as sa:
            await _call(sa, "kb_contribute_document", {"doc_id": doc_id})

        async with mcp(key_b) as sb:
            body = await _call(sb, "kb_search", {"query": "貘无线充电器", "scope": "shared"})
            assert body["total"] == 1 and body["items"][0]["doc_id"] == doc_id
            listed = await _call(sb, "kb_list_documents", {"scope": "shared"})
            assert any(i["id"] == doc_id for i in listed["items"])
            got = await _call(sb, "kb_get_document", {"doc_id": doc_id})
            assert got["content"] == "貘无线充电器私有拆解笔记。"


# ---------- 6) 更新 / 删除的索引一致性 ----------


class TestUpdateDelete:
    async def test_update_reindexes_and_delete_purges(self, mcp, key_a):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {
                "title": "可更新文档", "content": "旧关键词犰狳除湿机说明。",
            })
            doc_id = doc["id"]

            updated = await _call(session, "kb_update_document", {
                "doc_id": doc_id, "content": "新关键词鲸鲨破壁机食谱全文。",
            })
            assert updated["chunk_count"] >= 1

            body = await _call(session, "kb_search", {"query": "鲸鲨破壁机"})
            assert body["total"] == 1 and body["items"][0]["doc_id"] == doc_id
            assert (await _call(session, "kb_search", {"query": "犰狳除湿机"}))["total"] == 0

            res = await _call(session, "kb_delete_document", {"doc_id": doc_id})
            assert res == {"ok": True, "doc_id": doc_id}

            assert (await _call(session, "kb_search", {"query": "鲸鲨破壁机"}))["total"] == 0
            err = await _call_err(session, "kb_get_document", {"doc_id": doc_id})
            assert err["code"] == "not_found"

    async def test_update_empty_is_idempotent(self, mcp, key_a):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {
                "title": "幂等", "content": "树懒扫地机器人使用记录。",
            })
            same = await _call(session, "kb_update_document", {"doc_id": doc["id"]})
            assert same["title"] == "幂等"
            assert same["content"] == "树懒扫地机器人使用记录。"
            assert same["updated_at"] == doc["updated_at"]  # 未碰 updated_at

    async def test_b_cannot_delete_a_doc(self, mcp, key_a, key_b):
        async with mcp(key_a) as sa:
            doc = await _call(sa, "kb_add_document", {
                "title": "A私有", "content": "鼬鼯智能台灯专属记录。",
            })
            await _call(sa, "kb_contribute_document", {"doc_id": doc["id"]})  # 先共享 → B 可见

        async with mcp(key_b) as sb:
            # 可见但非 owner → forbidden
            err = await _call_err(sb, "kb_delete_document", {"doc_id": doc["id"]})
            assert err["code"] == "forbidden"


# ---------- 7) 贡献往返 + 统计 ----------


class TestContributeStats:
    async def test_contribute_revoke_roundtrip(self, mcp, key_a):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {"title": "往返", "content": "猞猁咖啡机共享正文。"})
            doc_id = doc["id"]

            c1 = await _call(session, "kb_contribute_document", {"doc_id": doc_id})
            assert c1["doc_id"] == doc_id and c1["shared_at"]
            err = await _call_err(session, "kb_contribute_document", {"doc_id": doc_id})
            assert err["code"] == "already_contributed"

            r1 = await _call(session, "kb_revoke_contribution", {"doc_id": doc_id})
            assert r1["ok"] is True
            err = await _call_err(session, "kb_revoke_contribution", {"doc_id": doc_id})
            assert err["code"] == "not_contributed"

    async def test_stats_counts(self, mcp, key_a, key_b):
        async with mcp(key_a) as session:
            await _call(session, "kb_add_document", {"title": "文档一", "content": "蜜袋鼯烘干机第一篇。"})
            await _call(session, "kb_add_document", {"title": "文档二", "content": "蜜袋鼯烘干机第二篇。"})
            await _call(session, "kb_search", {"query": "蜜袋鼯烘干机"})
            await _call(session, "kb_search", {"query": "烘干机 使用"})
            listed = await _call(session, "kb_list_documents", {"scope": "private"})
            assert listed["total"] == 2
            doc_id = listed["items"][0]["id"]
            await _call(session, "kb_contribute_document", {"doc_id": doc_id})

            stats = await _call(session, "kb_stats", {})
            assert stats["documents"] == 2
            assert stats["contributions"] == 1
            assert stats["searches_last_30d"] == 2  # 本测试恰好两次检索

        async with mcp(key_b) as sb:  # B 的口径不受 A 影响
            stats_b = await _call(sb, "kb_stats", {})
            assert stats_b["documents"] == 0 and stats_b["contributions"] == 0

    async def test_list_documents_scope_and_paging(self, mcp, key_a):
        async with mcp(key_a) as session:
            await _call(session, "kb_add_document", {"title": "匹配篇", "content": "沙丘猫路由器布线指南。", "tags": ["网络"]})
            await _call(session, "kb_add_document", {"title": "另一篇", "content": "无关内容食谱。"})
            body = await _call(session, "kb_list_documents", {"scope": "private"})
            assert body["total"] == 2 and body["limit"] == 20 and body["offset"] == 0
            body = await _call(session, "kb_list_documents", {"scope": "private", "keyword": "沙丘猫"})
            assert body["total"] == 1 and body["items"][0]["title"] == "匹配篇"
            body = await _call(session, "kb_list_documents", {"scope": "private", "tag": "网络"})
            assert body["total"] == 1
            body = await _call(session, "kb_list_documents", {"scope": "private", "limit": 1, "offset": 1})
            assert body["total"] == 2 and len(body["items"]) == 1


# ---------- 8) 事件埋点 ----------


class TestEvents:
    async def test_doc_create_and_search_events_written(self, mcp, key_a, user_a, read_events):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {
                "title": "埋点文档", "content": "兔狲智能音箱唤醒词测试。",
            })
            await _call(session, "kb_search", {"query": "兔狲智能音箱", "scope": "private", "top_k": 2})

        creates = read_events("doc_create")
        assert len(creates) == 1
        assert creates[0]["user_id"] == user_a["user"]["id"]
        assert creates[0]["doc_id"] == doc["id"]
        assert json.loads(creates[0]["detail"])["source"] == "agent"  # agent 通道标记

        searches = read_events("search")
        assert len(searches) == 1
        assert searches[0]["user_id"] == user_a["user"]["id"]
        assert json.loads(searches[0]["detail"])["query"] == "兔狲智能音箱"

    async def test_delete_event_written(self, mcp, key_a, read_events):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {"title": "删除埋点", "content": "短尾矮袋鼩内容。"})
            await _call(session, "kb_delete_document", {"doc_id": doc["id"]})
        types = [e["type"] for e in read_events()]
        assert "doc_delete" in types


# ---------- 9) 索引清理直查（delete 后 chunks 全清） ----------


class TestIndexCleanup:
    async def test_delete_clears_chunks_table(self, mcp, key_a):
        async with mcp(key_a) as session:
            doc = await _call(session, "kb_add_document", {
                "title": "索引清理", "content": "环尾狐猴扫地机器人长文。" * 50,
            })
            assert doc["chunk_count"] > 1
            await _call(session, "kb_delete_document", {"doc_id": doc["id"]})
        conn = get_connection()
        try:
            n = conn.execute("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)).fetchone()[0]
        finally:
            conn.close()
        assert n == 0
