"""health 接口：探活恒 200 + 向量库状态体检（vector_status 主动 KNN 探测）。

conftest 已设 KB_EMBED_BACKEND=fake，sqlite-vec 可用时向量路应全绿；
降级场景（运行降级 / 嵌入 off / 扩展缺失 / 维度不符）用 monkeypatch 模拟
或改表结构触发，无需真正卸载扩展。
"""
import pytest

from server.config import settings
from server.services import search
from server.services.embeddings import _OffEmbedder
from server.db.session import get_connection, vec_available, vec_ddl

VEC_FIELDS = {
    "extension_loaded",
    "table_exists",
    "mounted",
    "embedding_backend",
    "degraded",
    "operational",
    "probe_error",
    "search_mode",
}

vec_needed = pytest.mark.skipif(not vec_available(), reason="sqlite-vec 不可用时无向量库可检")


def test_health_ok(client):
    """探活字段向后兼容 + vector 字段形状完整；正常路径全绿（降级环境则呈降级形态）。"""
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["service"] == "personalkb"
    v = body["vector"]
    assert set(v) == VEC_FIELDS
    if vec_available():
        assert v["extension_loaded"] is True
        assert v["table_exists"] is True
        assert v["mounted"] is True
        assert v["embedding_backend"] == "fake"
        assert v["degraded"] is False
        assert v["probe_error"] is None
        assert v["operational"] is True
        assert v["search_mode"] == "hybrid"
    else:  # 未装 sqlite-vec 的环境：挂载失败 → 关键词模式，仍 200（探活语义）
        assert v["mounted"] is False
        assert v["operational"] is False
        assert v["search_mode"] == "keyword"


@vec_needed
def test_health_vec_broken(client, monkeypatch):
    """运行降级（编码/KNN 失败后置 _vec_broken）：挂载不受影响，运行不可用，仍 200。"""
    monkeypatch.setattr(search, "_vec_broken", True)
    r = client.get("/api/health")
    assert r.status_code == 200
    v = r.json()["vector"]
    assert v["mounted"] is True
    assert v["degraded"] is True
    assert v["operational"] is False
    assert v["search_mode"] == "keyword"


@vec_needed
def test_health_embed_off(client, monkeypatch):
    """嵌入 off：向量库本身可查（operational=True），但检索路退化为 keyword。"""
    monkeypatch.setattr(search, "get_embedder", lambda: _OffEmbedder())
    r = client.get("/api/health")
    assert r.status_code == 200
    v = r.json()["vector"]
    assert v["embedding_backend"] == "off"
    assert v["operational"] is True
    assert v["search_mode"] == "keyword"


def test_health_extension_missing(client, monkeypatch):
    """扩展加载失败：挂载/运行均不可用，health 仍 200（重启救不了未装的扩展）。"""
    monkeypatch.setattr(search, "vec_available", lambda: False)
    r = client.get("/api/health")
    assert r.status_code == 200
    v = r.json()["vector"]
    assert v["extension_loaded"] is False
    assert v["mounted"] is False
    assert v["operational"] is False
    assert v["search_mode"] == "keyword"


@vec_needed
def test_health_probe_dim_mismatch(client):
    """换模型未重建（表维度 ≠ 配置维度）：标志位全绿，只有主动探测能当场抓住。

    这正是选主动探测的理由——被动标志位在此场景下会误报健康，
    真实用户第一次检索才炸。改表后 finally 里恢复原维度，不污染其他用例。
    """
    conn = get_connection()
    try:
        conn.execute("DROP TABLE chunks_vec")
        conn.execute(
            f"CREATE VIRTUAL TABLE chunks_vec USING vec0(embedding float[{settings.embed_dim + 1}])"
        )
        conn.commit()

        r = client.get("/api/health")
        assert r.status_code == 200
        v = r.json()["vector"]
        assert v["mounted"] is True  # 挂载层全绿：扩展在、表也在
        assert v["degraded"] is False  # 还没发生过真实检索，降级开关未翻
        assert v["operational"] is False  # 探测抓住运行问题
        assert v["probe_error"]
        assert v["search_mode"] == "keyword"
    finally:
        conn.execute("DROP TABLE chunks_vec")
        conn.execute(vec_ddl())
        conn.commit()
        conn.close()
