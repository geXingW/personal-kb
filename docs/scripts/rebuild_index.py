"""全量重建检索索引（D3 维护脚本）。

用法（仓库根目录）：
  .venv/Scripts/python.exe docs/scripts/rebuild_index.py
  KB_DB_PATH=data/personalkb.db KB_EMBED_BACKEND=auto .venv/Scripts/python.exe docs/scripts/rebuild_index.py

用途：模型后补、切换嵌入模型或维度（KB_EMBED_DIM）后，对全部文档重新分块+嵌入。
（目标库路径经 KB_DB_PATH 环境变量指定——settings 在导入时读取。）
做法：清空 chunks 及两张虚表（虚表 DROP 后按当前维度重建，避免 vec0 维度残留），
再逐文档 reindex（幂等），最后打印统计。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # docs/scripts/ → 仓库根
sys.path.insert(0, str(ROOT))

from sqlmodel import Session, select  # noqa: E402

from server.services.embeddings import get_embedder  # noqa: E402
from server.services.search import reindex_document  # noqa: E402
from server.db.models import Document  # noqa: E402
from server.db.session import engine, get_connection, init_db, vec_available  # noqa: E402


def _reset_virtual_tables() -> None:
    """清空旧索引并按当前配置重建虚表（chunks_vec 维度取当前 KB_EMBED_DIM）。"""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM chunks")
        conn.execute("DROP TABLE IF EXISTS chunks_fts")
        try:
            conn.execute("DROP TABLE IF EXISTS chunks_vec")
        except Exception:  # noqa: BLE001 —— vec0 不可用（降级）时该表本就不存在
            pass
        conn.commit()
    finally:
        conn.close()
    init_db()  # 重建 chunks_fts（及可用时的 chunks_vec）


def main() -> int:
    init_db()  # 幂等：确保业务表与虚表存在
    started = time.perf_counter()
    _reset_virtual_tables()

    embed_mode = get_embedder().mode
    n_docs = n_chunks = 0
    with Session(engine) as session:
        for doc in session.exec(select(Document)).all():
            n_chunks += reindex_document(session, doc)
            n_docs += 1
        session.commit()

    took = time.perf_counter() - started
    vec_desc = "启用" if vec_available() else "不可用（纯关键词）"
    print(
        f"重建完成：文档 {n_docs} 篇 · 分块 {n_chunks} 块 · "
        f"嵌入后端 {embed_mode} · vec0 {vec_desc} · 耗时 {took:.1f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
