"""文档 CRUD、用户隔离、贡献（引用式共享）与级联删除测试。"""
from server.db.session import get_connection


def _create(client, headers, title="测试文档", content="正文内容", tags=None, content_type="markdown"):
    r = client.post(
        "/api/documents",
        json={"title": title, "content": content, "tags": tags or [], "content_type": content_type},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _db_count(sql, params=()):
    conn = get_connection()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


class TestCreateAndList:
    def test_create_defaults(self, client, user_a, auth_a):
        long_content = "知" * 200
        doc = _create(client, auth_a, title="向量检索笔记", content=long_content, tags=["AI", " AI ", "", "检索"])
        assert doc["source"] == "manual"  # REST 手动录入；agent 来源走 D4 MCP
        assert doc["owner_id"] == user_a["user"]["id"]
        assert doc["owner_name"] == "Alice"
        assert doc["chunk_count"] == 1  # D3：reindex 写实际分块数（200 字短文 1 块）
        assert doc["summary"] == "知" * 120  # §6：前 120 字摘要
        assert doc["tags"] == ["AI", "检索"]  # 去空白、去重
        assert doc["contributed"] is False

    def test_content_too_long_rejected(self, client, user_a, auth_a):
        r = client.post(
            "/api/documents",
            json={"title": "超长", "content": "x" * 1_000_001},
            headers=auth_a,
        )
        assert r.status_code == 400

    def test_list_mine_isolated(self, client, user_a, auth_a, user_b, auth_b):
        _create(client, auth_a, title="A1")
        _create(client, auth_a, title="A2")
        _create(client, auth_b, title="B1")
        assert client.get("/api/documents", headers=auth_a).json()["total"] == 2
        assert client.get("/api/documents", headers=auth_b).json()["total"] == 1

    def test_list_requires_auth(self, client):
        assert client.get("/api/documents").status_code == 401

    def test_pagination(self, client, user_a, auth_a):
        ids = {_create(client, auth_a, title=f"文档{i}")["id"] for i in range(5)}
        r1 = client.get("/api/documents?page=1&size=2", headers=auth_a).json()
        r2 = client.get("/api/documents?page=2&size=2", headers=auth_a).json()
        r3 = client.get("/api/documents?page=3&size=2", headers=auth_a).json()
        assert r1["total"] == 5 and len(r1["items"]) == 2
        paged = {d["id"] for d in r1["items"] + r2["items"] + r3["items"]}
        assert paged == ids and len(r3["items"]) == 1
        assert client.get("/api/documents?size=101", headers=auth_a).status_code == 400

    def test_keyword_matches_title_and_content(self, client, user_a, auth_a):
        _create(client, auth_a, title="SQLite 笔记", content="AAAA")
        _create(client, auth_a, title="其他主题", content="SQLite WAL 原理")
        r = client.get("/api/documents?keyword=SQLite", headers=auth_a).json()
        assert r["total"] == 2  # 标题命中 + 正文命中
        r = client.get("/api/documents?keyword=笔记", headers=auth_a).json()
        assert r["total"] == 1

    def test_keyword_like_chars_escaped(self, client, user_a, auth_a):
        _create(client, auth_a, title="增长100%报告")
        _create(client, auth_a, title="增长200报告")
        r = client.get("/api/documents?keyword=100%25", headers=auth_a).json()  # URL 编码的 "100%"
        assert r["total"] == 1  # % 不作通配符，仅字面匹配第一篇

    def test_tag_filter(self, client, user_a, auth_a):
        _create(client, auth_a, title="带标签", tags=["AI"])
        _create(client, auth_a, title="另一篇", tags=["db"])
        assert client.get("/api/documents?tag=AI", headers=auth_a).json()["total"] == 1
        assert client.get("/api/documents?tag=不存在", headers=auth_a).json()["total"] == 0

    def test_source_filter(self, client, user_a, auth_a):
        _create(client, auth_a, title="手动")
        assert client.get("/api/documents?source=manual", headers=auth_a).json()["total"] == 1
        assert client.get("/api/documents?source=agent", headers=auth_a).json()["total"] == 0


class TestDetailUpdateDelete:
    def test_detail_roundtrip(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="详情", content="# 内容", tags=["t"])
        r = client.get(f"/api/documents/{doc['id']}", headers=auth_a)
        assert r.status_code == 200
        body = r.json()
        assert body["content"] == "# 内容"
        assert body["tags"] == ["t"]

    def test_update_title_only(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="旧标题", content="正文")
        r = client.put(f"/api/documents/{doc['id']}", json={"title": "新标题"}, headers=auth_a)
        assert r.status_code == 200
        body = r.json()
        assert body["title"] == "新标题"
        assert body["content"] == "正文"  # 未传 content 不动正文
        assert body["updated_at"] >= doc["updated_at"]

    def test_update_content_resets_chunk_count(self, client, user_a, auth_a):
        """content 变更 → 幂等重建索引（D3：reindex 写实际分块数）。"""
        doc = _create(client, auth_a, content="旧正文")
        conn = get_connection()  # 模拟历史脏数据：chunk_count 与实际分块不符
        try:
            conn.execute("UPDATE documents SET chunk_count = 3 WHERE id = ?", (doc["id"],))
            conn.commit()
        finally:
            conn.close()
        r = client.put(f"/api/documents/{doc['id']}", json={"content": "新正文"}, headers=auth_a)
        assert r.json()["chunk_count"] == 1  # 重建后为实际分块数
        assert r.json()["summary"] == "新正文"

    def test_update_empty_payload_noop(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="标题")
        r = client.put(f"/api/documents/{doc['id']}", json={}, headers=auth_a)
        assert r.status_code == 200
        assert r.json()["updated_at"] == doc["updated_at"]  # 无变更不碰 updated_at

    def test_delete_own(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="待删")
        r = client.delete(f"/api/documents/{doc['id']}", headers=auth_a)
        assert r.status_code == 200 and r.json()["ok"] is True
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_a).status_code == 404
        assert client.get("/api/documents", headers=auth_a).json()["total"] == 0

    def test_lifecycle_events(self, client, user_a, auth_a, read_events):
        doc = _create(client, auth_a, title="生命周期")
        client.put(f"/api/documents/{doc['id']}", json={"title": "生命周期2"}, headers=auth_a)
        client.delete(f"/api/documents/{doc['id']}", headers=auth_a)
        events = [e for e in read_events() if e["doc_id"] == doc["id"]]
        assert [e["type"] for e in events] == ["doc_create", "doc_update", "doc_delete"]
        assert all(e["user_id"] == user_a["user"]["id"] for e in events)


class TestIsolation:
    """§5 隔离规则：不可见 → 404；可见但非 owner → 403。"""

    def test_private_doc_invisible_to_other(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a, title="A 的私有")  # 未贡献 → bob 不可见
        for method in ("get", "delete"):
            r = getattr(client, method)(f"/api/documents/{doc['id']}", headers=auth_b)
            assert r.status_code == 404, method
        r = client.put(f"/api/documents/{doc['id']}", json={"title": "篡改"}, headers=auth_b)
        assert r.status_code == 404
        r = client.put(f"/api/documents/{doc['id']}", json={"title": "篡改"}, headers=auth_b)
        assert r.status_code == 404
        assert client.get("/api/documents?scope=all", headers=auth_b).json()["total"] == 0
        # a 自己仍然可见可写
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_a).status_code == 200

    def test_documents_require_auth(self, client):
        assert client.get("/api/documents").status_code == 401
        assert client.post("/api/documents", json={"title": "x"}).status_code == 401


class TestContribution:
    def test_contribute_flow_visibility(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a, title="共享知识", content="内容")
        r = client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert r.status_code == 201 and r.json()["shared_at"]

        # bob：共享库可见、all 可见、详情可读
        shared = client.get("/api/documents?scope=shared", headers=auth_b).json()
        assert shared["total"] == 1
        assert shared["items"][0]["owner_name"] == "Alice"
        assert shared["items"][0]["contributed"] is True
        assert client.get("/api/documents?scope=all", headers=auth_b).json()["total"] == 1
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_b).status_code == 200

        # alice：我的列表带已贡献标记
        mine = client.get("/api/documents?scope=mine", headers=auth_a).json()
        assert mine["items"][0]["contributed"] is True

    def test_contribute_duplicate_400(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        assert client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a).status_code == 201
        r = client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "already_contributed"

    def test_contribute_invisible_doc_404(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a)  # 私有
        r = client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_b)
        assert r.status_code == 404

    def test_non_owner_forbidden_on_shared(self, client, user_a, auth_a, user_b, auth_b):
        """可见（已贡献）但非 owner：一切写操作 403。"""
        doc = _create(client, auth_a, title="共享")
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert client.put(f"/api/documents/{doc['id']}", json={"title": "篡改"}, headers=auth_b).status_code == 403
        assert client.delete(f"/api/documents/{doc['id']}", headers=auth_b).status_code == 403
        r = client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_b)
        assert r.status_code == 403
        assert client.delete(f"/api/documents/{doc['id']}/contribute", headers=auth_b).status_code == 403
        # 原文未被篡改
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_b).json()["title"] == "共享"

    def test_revoke_flow(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        r = client.delete(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert r.status_code == 200
        # 撤回即时失效：bob 不再看得到
        assert client.get("/api/documents?scope=shared", headers=auth_b).json()["total"] == 0
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_b).status_code == 404
        # alice 自己不受影响
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_a).status_code == 200
        assert client.get("/api/documents?scope=mine", headers=auth_a).json()["items"][0]["contributed"] is False

    def test_revoke_not_contributed_400(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        r = client.delete(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "not_contributed"

    def test_delete_cascades_contribution(self, client, user_a, auth_a, user_b, auth_b):
        """D2 引用式核心：删文档 → 贡献级联消失，共享库即时失效，数据不复制。"""
        doc = _create(client, auth_a, title="级联")
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert client.get("/api/documents?scope=shared", headers=auth_b).json()["total"] == 1

        client.delete(f"/api/documents/{doc['id']}", headers=auth_a)

        assert client.get("/api/documents?scope=shared", headers=auth_b).json()["total"] == 0
        assert _db_count("SELECT COUNT(*) FROM contributions WHERE doc_id = ?", (doc["id"],)) == 0
        assert _db_count("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)) == 0
        assert _db_count("SELECT COUNT(*) FROM documents WHERE id = ?", (doc["id"],)) == 0

    def test_contribute_revoke_events(self, client, user_a, auth_a, read_events):
        doc = _create(client, auth_a, title="事件")
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        client.delete(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        types = [e["type"] for e in read_events() if e["doc_id"] == doc["id"]]
        assert types == ["doc_create", "contribute", "revoke"]
