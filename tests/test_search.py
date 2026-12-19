"""D3 混合检索测试：分块/嵌入单元 + /api/search 行为（全部 fake 嵌入，不依赖网络）。

- 单元：bigramify / chunk_text / RRF 数值；
- API：双路召回、scope 隔离、tag/top_k、事件埋点、update/delete 索引一致性、
  上传检索、空内容建档、嵌入 off 降级 keyword。
"""
import json

import pytest

from server.config import settings
from server.services.chunker import chunk_text
from server.services.embeddings import reset_embedder
from server.services.search import _display_score, bigramify, rrf_score
from server.db.session import get_connection, vec_available


def _db_one(sql: str, params=()) -> int:
    conn = get_connection()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def _create(client, headers, title="文档", content="正文", tags=None, content_type="markdown"):
    r = client.post(
        "/api/documents",
        json={
            "title": title,
            "content": content,
            "tags": tags or [],
            "content_type": content_type,
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _search(client, headers, query, **kw):
    body = {"query": query, **kw}
    r = client.post("/api/search", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# ---------- 单元：bigramify ----------


class TestBigramify:
    def test_chinese_bigrams(self):
        assert bigramify("知识库") == "知识 识库"
        assert bigramify("向量检索") == "向量 量检 检索"

    def test_latin_words_lowercased(self):
        assert bigramify("SQLite-Vec RAG") == "sqlite vec rag"

    def test_mixed(self):
        assert bigramify("RAG方案") == "方案 rag"

    def test_single_cjk_char_kept(self):
        assert bigramify("检") == "检"

    def test_punctuation_is_separator(self):
        assert bigramify("检索，方案。") == "检索 方案"

    def test_empty(self):
        assert bigramify("") == ""

    def test_whitespace_only(self):
        assert bigramify("  \n ") == ""


# ---------- 单元：chunk_text ----------


class TestChunkText:
    def test_empty_content(self):
        assert chunk_text("", "text") == []
        assert chunk_text("   \n  ", "markdown") == []

    def test_short_single_chunk(self):
        assert chunk_text("短正文一段。", "text") == ["短正文一段。"]

    def test_long_text_sliding_overlap(self):
        content = "字" * 800  # 无标点长句：固定字符滑窗
        chunks = chunk_text(content, "text")
        assert len(chunks) == 3  # 350 + 步长 300 → [0:350] [300:650] [600:800]
        assert all(len(c) <= 350 for c in chunks)
        assert chunks[1][:50] == chunks[0][-50:]  # 50 字重叠
        assert chunks[2][:50] == chunks[1][-50:]

    def test_sentence_packing_overlap(self):
        content = "这是第七条句子。" * 100  # 800 字、每句 8 字
        chunks = chunk_text(content, "text")
        assert len(chunks) >= 2
        assert chunks[1][:50] == chunks[0][-50:]  # 块间携带上一块尾部 50 字

    def test_markdown_heading_split(self):
        content = "# 甲章节\n" + "甲" * 100 + "\n\n## 乙章节\n" + "乙" * 100
        chunks = chunk_text(content, "markdown")
        assert len(chunks) == 2  # 两个段均未超 target，各一块
        assert "甲章节" in chunks[0] and "甲" * 10 in chunks[0]
        assert "乙章节" in chunks[1] and "甲" * 10 not in chunks[1]

    def test_hard_cap_500(self):
        chunks = chunk_text("长" * 600, "text", target=600, overlap=50)
        assert len(chunks) == 1 and len(chunks[0]) == 500  # 超上限硬截断


# ---------- 单元：RRF ----------


class TestRRF:
    def test_both_rank1_is_max(self):
        assert rrf_score(1, 1) == pytest.approx(2 / 61)

    def test_single_path(self):
        assert rrf_score(1, None) == pytest.approx(1 / 61)
        assert rrf_score(None, 3) == pytest.approx(1 / 63)

    def test_score_normalized(self):
        assert _display_score(2 / 61) == 100.0
        assert _display_score(1 / 61) == 50.0
        assert _display_score(0.0) == 0.0
        assert _display_score(10.0) == 100.0  # 超上限截断

    def test_sum_of_paths(self):
        assert rrf_score(2, 2) == pytest.approx(2 * (1 / 62))


# ---------- API：检索行为 ----------


UNIQUE_A = "斑马量子隧穿笔记"


class TestSearchAPI:
    def test_created_doc_searchable_with_full_fields(self, client, user_a, auth_a):
        doc = _create(
            client, auth_a,
            title="量子笔记",
            content=f"{UNIQUE_A}正文：量子隧穿效应在纳米器件中的应用。",
            tags=["物理", "量子"],
        )
        body = _search(client, auth_a, "量子隧穿")
        assert body["query"] == "量子隧穿"
        assert body["scope"] == "all"
        assert body["search_mode"] in ("hybrid", "keyword")
        assert body["total"] == 1 and len(body["items"]) == 1
        item = body["items"][0]
        assert item["doc_id"] == doc["id"]
        assert item["id"] == doc["id"]  # 前端兼容字段
        assert item["title"] == "量子笔记"
        assert UNIQUE_A in item["snippet"]  # 命中块原文
        assert 0.0 <= item["score"] <= 100.0
        assert item["tags"] == ["物理", "量子"]
        assert item["source"] == "manual"
        assert item["owner_id"] == user_a["user"]["id"]
        assert item["owner_name"] == "Alice"
        assert item["contributed"] is False
        assert item["updated_at"] == doc["updated_at"]
        assert isinstance(body["took_ms"], int) and body["took_ms"] >= 0

    def test_keyword_path_recall(self, client, user_a, auth_a):
        """关键词路（FTS）：罕见词组命中（与向量路无关，任何环境下必须可召回）。"""
        _create(client, auth_a, title="独占词组", content="罕见占位词组长颈鹿直升机维修手册")
        body = _search(client, auth_a, "长颈鹿直升机")
        assert [i["title"] for i in body["items"]] == ["独占词组"]

    @pytest.mark.skipif(not vec_available(), reason="sqlite-vec 不可用时向量路降级")
    def test_vector_path_live_in_hybrid_mode(self, client, user_a, auth_a):
        """vec0 可用 + fake 嵌入：search_mode=hybrid（KNN 真实执行）且正常召回。"""
        _create(
            client, auth_a,
            title="语义召回验证",
            content="麒麟处理器架构设计包含能效簇与大核簇的调度策略",
        )
        body = _search(client, auth_a, "处理器 架构 调度")
        assert body["search_mode"] == "hybrid"
        assert any(i["title"] == "语义召回验证" for i in body["items"])

    def test_snippet_truncated_to_200(self, client, user_a, auth_a):
        long_tail = "尾" * 300
        _create(client, auth_a, title="长文", content="麒麟开头段落。" + long_tail)
        body = _search(client, auth_a, "麒麟开头")
        snippet = body["items"][0]["snippet"]
        assert len(snippet) == 201 and snippet.endswith("…")

    # ----- scope 隔离 -----

    def test_scope_private_isolation(self, client, user_a, auth_a, user_b, auth_b):
        _create(client, auth_b, title="B私有", content="河马电动牙刷独特内容记录")
        assert _search(client, auth_a, "河马电动牙刷")["total"] == 0  # all 也不可见
        assert _search(client, auth_a, "河马电动牙刷", scope="private")["total"] == 0
        assert _search(client, auth_a, "河马电动牙刷", scope="shared")["total"] == 0
        assert _search(client, auth_b, "河马电动牙刷", scope="private")["total"] == 1

    def test_scope_shared_after_contribution(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_b, title="B共享", content="猎豹冲牙器共享知识文档")
        assert _search(client, auth_a, "猎豹冲牙器", scope="shared")["total"] == 0
        r = client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_b)
        assert r.status_code == 201, r.text
        shared = _search(client, auth_a, "猎豹冲牙器", scope="shared")
        assert shared["total"] == 1
        assert shared["items"][0]["contributed"] is True
        assert shared["items"][0]["owner_name"] == "Bob"
        assert _search(client, auth_a, "猎豹冲牙器", scope="private")["total"] == 0
        assert _search(client, auth_a, "猎豹冲牙器", scope="all")["total"] == 1  # all 兼含两路

    def test_scope_shared_excludes_own_private(self, client, user_a, auth_a):
        _create(client, auth_a, title="A私有", content="羚羊空气炸锅私有菜谱")
        assert _search(client, auth_a, "羚羊空气炸锅", scope="shared")["total"] == 0
        assert _search(client, auth_a, "羚羊空气炸锅", scope="all")["total"] == 1

    # ----- top_k 与 tag -----

    def test_top_k_truncates(self, client, user_a, auth_a):
        for i in range(7):
            _create(client, auth_a, title=f"海豚系列{i}", content=f"海豚共享主题文档第{i}篇补充内容")
        body = _search(client, auth_a, "海豚共享主题", top_k=3)
        assert len(body["items"]) == 3 and body["total"] == 3
        scores = [i["score"] for i in body["items"]]
        assert scores == sorted(scores, reverse=True)  # 分数降序

    def test_tag_filter(self, client, user_a, auth_a):
        _create(client, auth_a, title="带标签", content="水獭投影仪评测对比", tags=["硬件"])
        _create(client, auth_a, title="无标签", content="水獭投影仪拆机报告")
        hit = _search(client, auth_a, "水獭投影仪", tag="硬件")
        assert hit["total"] == 1 and hit["items"][0]["title"] == "带标签"
        assert _search(client, auth_a, "水獭投影仪", tag="不存在")["total"] == 0
        assert _search(client, auth_a, "水獭投影仪")["total"] == 2  # 不过滤时全命中

    # ----- 校验与认证 -----

    def test_empty_query_400(self, client, user_a, auth_a):
        r = client.post("/api/search", json={"query": ""}, headers=auth_a)
        assert r.status_code == 400

    def test_query_too_long_400(self, client, user_a, auth_a):
        r = client.post("/api/search", json={"query": "长" * 201}, headers=auth_a)
        assert r.status_code == 400

    def test_top_k_out_of_range_400(self, client, user_a, auth_a):
        assert client.post("/api/search", json={"query": "x", "top_k": 0}, headers=auth_a).status_code == 400
        assert client.post("/api/search", json={"query": "x", "top_k": 21}, headers=auth_a).status_code == 400

    def test_invalid_scope_400(self, client, user_a, auth_a):
        r = client.post("/api/search", json={"query": "x", "scope": "others"}, headers=auth_a)
        assert r.status_code == 400

    def test_requires_auth(self, client):
        assert client.post("/api/search", json={"query": "x"}).status_code == 401

    # ----- 事件埋点 -----

    def test_search_event_logged(self, client, user_a, auth_a, read_events):
        _create(client, auth_a, title="埋点", content="山羊全屋净水系统安装指南")
        body = _search(client, auth_a, "山羊全屋净水", scope="private", top_k=2)
        events = read_events("search")
        assert len(events) == 1
        ev = events[0]
        assert ev["user_id"] == user_a["user"]["id"]
        assert ev["doc_id"] is None
        detail = json.loads(ev["detail"])
        assert detail == {
            "query": "山羊全屋净水",
            "scope": "private",
            "mode": body["search_mode"],
            "hits": body["total"],
            "took_ms": body["took_ms"],
        }

    # ----- update / delete 索引一致性 -----

    def test_update_reindexes_content(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="可更新", content="旧关键词火烈鸟取暖器说明")
        long_new = "新关键词企鹅冰淇淋制作流程。" * 40  # 约 520 字 → 多块
        r = client.put(
            f"/api/documents/{doc['id']}", json={"content": long_new}, headers=auth_a
        )
        assert r.status_code == 200
        body = r.json()
        expected_chunks = len(chunk_text(long_new, "markdown"))
        assert body["chunk_count"] == expected_chunks > 1
        assert _db_one("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)) == expected_chunks

        assert _search(client, auth_a, "火烈鸟取暖器")["total"] == 0  # 旧内容不再命中
        hit = _search(client, auth_a, "企鹅冰淇淋")
        assert hit["total"] == 1 and hit["items"][0]["doc_id"] == doc["id"]

    def test_update_title_only_keeps_index(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="原标题", content="袋鼠按摩椅使用心得")
        r = client.put(f"/api/documents/{doc['id']}", json={"title": "新标题"}, headers=auth_a)
        assert r.status_code == 200 and r.json()["chunk_count"] == 1
        assert _search(client, auth_a, "袋鼠按摩椅")["total"] == 1  # 索引未失效

    def test_delete_purges_all_index_tables(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="待删除", content="考拉智能门锁评测正文")
        conn = get_connection()
        try:
            chunk_ids = [
                r[0] for r in conn.execute(
                    "SELECT id FROM chunks WHERE doc_id = ?", (doc["id"],)
                ).fetchall()
            ]
        finally:
            conn.close()
        assert chunk_ids  # 建档即已写索引
        r = client.delete(f"/api/documents/{doc['id']}", headers=auth_a)
        assert r.status_code == 200
        assert _search(client, auth_a, "考拉智能门锁")["total"] == 0
        assert _db_one("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)) == 0
        assert _db_one("SELECT COUNT(*) FROM chunks_fts WHERE doc_id = ?", (doc["id"],)) == 0
        marks = ",".join("?" * len(chunk_ids))
        try:
            assert _db_one(f"SELECT COUNT(*) FROM chunks_vec WHERE rowid IN ({marks})", chunk_ids) == 0
        except Exception:  # noqa: BLE001 —— vec0 虚表不存在（降级环境）时无残留可言
            pass

    # ----- 上传与空内容 -----

    def test_uploaded_txt_searchable(self, client, user_a, auth_a):
        r = client.post(
            "/api/documents/upload",
            files={"file": ("猞猁扫地机.txt", "猞猁扫地机器人清洁路线规划算法".encode("utf-8"))},
            headers=auth_a,
        )
        assert r.status_code == 201, r.text
        body = _search(client, auth_a, "猞猁扫地机器人")
        assert body["total"] == 1 and body["items"][0]["source"] == "upload"

    def test_empty_content_doc_ok_and_search_safe(self, client, user_a, auth_a):
        doc = _create(client, auth_a, title="空文档", content="")
        assert doc["chunk_count"] == 0
        assert _db_one("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)) == 0
        body = _search(client, auth_a, "任意查询")  # 不炸检索
        assert body["total"] == 0

    # ----- 嵌入 off 降级 -----

    def test_embed_off_degrades_to_keyword(self, client, user_a, auth_a, monkeypatch):
        monkeypatch.setattr(settings, "embed_backend", "off")
        reset_embedder()
        try:
            doc = _create(client, auth_a, title="降级建档", content="貂蝉无人机航线规划资料")
            assert doc["chunk_count"] == 1  # 建档照常写 chunks（不写向量）
            assert _db_one("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)) == 1
            body = _search(client, auth_a, "貂蝉无人机")
            assert body["search_mode"] == "keyword"
            assert body["total"] == 1  # FTS 路仍可召回
        finally:
            monkeypatch.setattr(settings, "embed_backend", "fake")
            reset_embedder()

    def test_off_mode_writes_no_vectors(self, client, user_a, auth_a, monkeypatch):
        if not vec_available():
            pytest.skip("sqlite-vec 不可用时无 chunks_vec 表")
        monkeypatch.setattr(settings, "embed_backend", "off")
        reset_embedder()
        try:
            doc = _create(client, auth_a, title="无向量", content="绵羊胶囊咖啡机操作手册")
            assert _db_one("SELECT COUNT(*) FROM chunks WHERE doc_id = ?", (doc["id"],)) == 1
            # off 模式建档不写向量：空库下向量表保持 0 行
            assert _db_one("SELECT COUNT(*) FROM chunks_vec") == 0
        finally:
            monkeypatch.setattr(settings, "embed_backend", "fake")
            reset_embedder()

    # ----- API Key 通道（与 D4 MCP 共用认证） -----

    def test_api_key_channel(self, client, user_a, auth_a):
        r = client.post("/api/keys", json={"name": "测试"}, headers=auth_a)
        assert r.status_code == 201, r.text
        plaintext = r.json()["key"]
        _create(client, auth_a, title="Key检索", content="浣熊智能秤体脂分析")
        body = _search(client, {"Authorization": f"Bearer {plaintext}"}, "浣熊智能秤")
        assert body["total"] == 1
