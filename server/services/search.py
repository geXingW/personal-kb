"""混合检索核心（D3）：分块入库 + FTS5 关键词路 + sqlite-vec 向量路 + RRF 融合。

三个导出契约（REST /api/search 与 D4 MCP kb_search 共用，签名不得变更）：
- reindex_document(session, doc) -> int：幂等重建（先 purge 再分块+嵌入+写三处），
  更新并返回 doc.chunk_count；
- purge_document_index(session, doc_id) -> None：清该 doc 在 chunks / chunks_vec /
  chunks_fts 的全部行（两张虚表不参与外键级联，删除文档前必须显式调用）；
- hybrid_search(session, user_id, query, scope, top_k, tag) -> dict：
  响应形状见模块底部示例（POST /api/search 的响应体逐字段一致）。

中文检索约定：FTS5 text 列与 MATCH 查询均存/查 bigramify 后的串
（CJK 相邻 2-gram + 拉丁小写词，见 chunker.token_segments）；
向量路 KNN 走 chunks_vec（rowid 与 chunks.id 一致，embedding 以 JSON 文本绑定）。
"""
import json
import sys
import time

from sqlalchemy import bindparam, exists, text
from sqlalchemy import select as sa_select
from sqlmodel import Session

from server.config import settings
from server.services.chunker import chunk_text, token_segments
from server.services.embeddings import get_embedder
from server.services.events import log_event
from server.services.growth import award_points
from server.db.models import Chunk, Contribution, DocShare, Document, ProjectMember, User
from server.db.session import vec_available

RECALL_K = 20  # 每路召回的 chunk 数上限
RRF_K = 60  # RRF 常数：score = Σ 1/(60+rank)
SNIPPET_CHARS = 200
# KNN 距离阈值：向量均 L2 归一化，distance = sqrt(2-2cos)，
# 零相关（cos=0）时 ≈1.414。丢弃 ≥1.3 的命中（cos<0.155 视为无关），
# 避免 KNN 在小库/换内容后把毫无关联的块当作召回（fake 词袋不共享 token 即零相关；
# 真实 bge 模型无关文本 cos 通常 ≥0.3，不受影响）。
VEC_DIST_MAX = 1.3

_vec_broken = False  # 进程内 vec 写/读失败后的降级开关（只警告一次）
_vec_warned = False


def bigramify(text_value: str) -> str:
    """FTS5 预处理：token_segments 以空格连接（CJK bigram + 拉丁小写词）。"""
    return " ".join(token_segments(text_value))


def _fts_match_expr(query: str) -> str:
    """MATCH 表达式：query 的各 term 引号包裹后以 " OR " 连接（防 FTS 保留字）。"""
    return " OR ".join(f'"{t}"' for t in token_segments(query))


def _warn_vec_once(message: str) -> None:
    global _vec_warned
    if not _vec_warned:
        _vec_warned = True
        print(f"[personalkb] {message}", file=sys.stderr)


def _vec_table_exists(session: Session) -> bool:
    return (
        session.execute(
            text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'chunks_vec'")
        ).first()
        is not None
    )


def _vec_usable(session: Session) -> bool:
    return vec_available() and not _vec_broken and _vec_table_exists(session)


def vector_status(session: Session) -> dict:
    """向量库状态体检（/api/health 消费；只读，不翻转任何降级标志）。

    mounted = 扩展已加载 && 虚表存在（挂载）；operational = mounted && 未降级
    && KNN 探测通过（运行）。探测对 chunks_vec 发零向量 KNN k=1（亚毫秒级
    只读查询），可提前暴露换模型未重建的维度不符——这类错误平时只在真实
    检索时才炸、炸完才置降级标志。
    """
    extension_loaded = vec_available()
    table_exists = _vec_table_exists(session)  # sqlite_master 记录，与本进程扩展加载无关
    mounted = extension_loaded and table_exists
    backend = get_embedder().mode
    probe_error = None
    if mounted and not _vec_broken:
        try:
            session.execute(
                text("SELECT rowid, distance FROM chunks_vec WHERE embedding MATCH :q AND k = 1"),
                {"q": json.dumps([0.0] * settings.embed_dim)},
            ).all()
        except Exception as e:  # noqa: BLE001 —— 探测失败本身即状态，不能炸 health
            probe_error = str(e)
    operational = mounted and not _vec_broken and probe_error is None
    # 与 hybrid_search 的 search_mode 同口径（嵌入可用 + vec 可查未降级），外加探测结果
    search_mode = "hybrid" if operational and backend != "off" else "keyword"
    return {
        "extension_loaded": extension_loaded,
        "table_exists": table_exists,
        "mounted": mounted,
        "embedding_backend": backend,
        "degraded": _vec_broken,
        "operational": operational,
        "probe_error": probe_error,
        "search_mode": search_mode,
    }


# ---------- 索引维护 ----------


def purge_document_index(session: Session, doc_id: int) -> None:
    """清除该 doc 的全部索引行。chunks 有 FK 级联，两张虚表没有，必须显式删。"""
    if vec_available() and _vec_table_exists(session):
        session.execute(
            text("DELETE FROM chunks_vec WHERE rowid IN (SELECT id FROM chunks WHERE doc_id = :d)"),
            {"d": doc_id},
        )
    session.execute(text("DELETE FROM chunks_fts WHERE doc_id = :d"), {"d": doc_id})
    session.execute(text("DELETE FROM chunks WHERE doc_id = :d"), {"d": doc_id})


def reindex_document(session: Session, doc: Document) -> int:
    """幂等重建：purge 旧索引 → 分块 → 嵌入 → 写 chunks/chunks_vec/chunks_fts。

    嵌入 off 时照常写 chunks 与 chunks_fts（chunk_count = 分块数），仅跳过向量。
    与调用方共用同一 Session/事务，由请求级依赖统一 commit。
    """
    global _vec_broken
    purge_document_index(session, doc.id)

    texts = chunk_text(doc.content or "", doc.content_type)
    if not texts:
        doc.chunk_count = 0
        session.add(doc)
        return 0

    chunks = [Chunk(doc_id=doc.id, seq=i, text=t) for i, t in enumerate(texts)]
    session.add_all(chunks)
    session.flush()  # 取自增 id 作 chunks_vec 的 rowid

    want_vec = get_embedder().mode != "off" and _vec_usable(session)
    vecs = None
    vec_failed = False
    if want_vec:
        try:
            encoded = get_embedder().encode(texts)
            if encoded and all(len(v) == settings.embed_dim for v in encoded):
                vecs = encoded
            else:  # 维度不符（换模型未重建等）：跳过向量，进程内降级
                vec_failed = True
        except Exception as e:  # noqa: BLE001 —— 编码失败按降级处理，不阻断建档
            vec_failed = True
            _warn_vec_once(f"文档向量编码失败: {e}")

    for i, chunk in enumerate(chunks):
        session.execute(
            text("INSERT INTO chunks_fts(text, doc_id, chunk_id) VALUES (:t, :d, :c)"),
            {"t": bigramify(chunk.text), "d": doc.id, "c": chunk.id},
        )
        if vecs is not None:
            session.execute(
                text("INSERT INTO chunks_vec(rowid, embedding) VALUES (:r, :e)"),
                {"r": chunk.id, "e": json.dumps(vecs[i])},
            )

    if vec_failed:  # vecs 为 None → 未写过任何向量行，无残行可清
        _vec_broken = True
        _warn_vec_once("向量编码不可用（维度不符或编码失败），本进程检索走关键词路")

    doc.chunk_count = len(chunks)
    session.add(doc)
    return doc.chunk_count


# ---------- 召回 ----------


def _knn_doc_order(session: Session, query: str) -> list[tuple[int, str]]:
    """向量路：KNN top20 → [(doc_id, chunk_text)]，按距离升序，同 doc 取最优块。"""
    global _vec_broken
    embedder = get_embedder()
    if embedder.mode == "off" or not _vec_usable(session):
        return []
    try:
        qvec = embedder.encode_query(query)
        if qvec is None or len(qvec) != settings.embed_dim:
            return []
        rows = session.execute(
            text("SELECT rowid, distance FROM chunks_vec WHERE embedding MATCH :q AND k = 20"),
            {"q": json.dumps(qvec)},
        ).all()
    except Exception as e:  # noqa: BLE001 —— vec0 查询失败（维度不符等）降级关键词
        _vec_broken = True
        _warn_vec_once(f"向量 KNN 查询失败，本进程检索走关键词路: {e}")
        return []
    rows = [r for r in rows if r[1] < VEC_DIST_MAX]  # 丢弃零相关 junk 命中
    if not rows:
        return []
    chunk_ids = [r[0] for r in rows]
    chunk_rows = session.execute(
        text("SELECT id, doc_id, text FROM chunks WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": chunk_ids},
    ).all()
    by_id = {c[0]: (c[1], c[2]) for c in chunk_rows}
    seen: set[int] = set()
    ordered: list[tuple[int, str]] = []
    for rid in chunk_ids:  # 保持 KNN 距离序；同 doc 只保留最优（最先出现）块
        hit = by_id.get(rid)
        if hit is None or hit[0] in seen:
            continue
        seen.add(hit[0])
        ordered.append(hit)
    return ordered


def _fts_doc_order(session: Session, query: str) -> list[tuple[int, str]]:
    """关键词路：FTS MATCH top20 → [(doc_id, chunk_text)]，同 doc 取最优块。"""
    expr = _fts_match_expr(query)
    if not expr:
        return []
    try:
        rows = session.execute(
            text(
                "SELECT chunk_id, doc_id FROM chunks_fts "
                "WHERE chunks_fts MATCH :q ORDER BY rank LIMIT 20"
            ),
            {"q": expr},
        ).all()
    except Exception:  # 查询语法异常视作无命中，不炸检索
        return []
    if not rows:
        return []
    chunk_ids = [r[0] for r in rows]
    chunk_rows = session.execute(
        text("SELECT id, doc_id, text FROM chunks WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": chunk_ids},
    ).all()
    by_id = {c[0]: (c[1], c[2]) for c in chunk_rows}
    seen: set[int] = set()
    ordered: list[tuple[int, str]] = []
    for cid in chunk_ids:  # 保持 FTS rank 序；同 doc 只保留最优块
        hit = by_id.get(cid)
        if hit is None or hit[0] in seen:
            continue
        seen.add(hit[0])
        ordered.append(hit)
    return ordered


# ---------- RRF 融合 ----------


def rrf_score(vec_rank: int | None, fts_rank: int | None) -> float:
    """RRF：rank 从 1 起，score = Σ 1/(60+rank)（单路出现计一次）。"""
    total = 0.0
    for rank in (vec_rank, fts_rank):
        if rank is not None:
            total += 1.0 / (RRF_K + rank)
    return total


MAX_RRF = 2.0 / (RRF_K + 1)  # 双路皆 rank=1 的理论上限（2/61），用于归一化到 0~100


def _display_score(rrf: float) -> float:
    return round(min(100.0, rrf / MAX_RRF * 100), 1)


def _snippet(chunk_text_value: str) -> str:
    if len(chunk_text_value) <= SNIPPET_CHARS:
        return chunk_text_value
    return chunk_text_value[:SNIPPET_CHARS] + "…"


# ---------- 混合检索主入口 ----------


def hybrid_search(
    session: Session,
    user_id: int,
    query: str,
    scope: str = "all",
    top_k: int = 5,
    tag: str | None = None,
) -> dict:
    """混合检索 + scope 隔离 + RRF 融合（响应形状见模块 docstring 顶部说明）。

    响应示例：
      {"query": "...", "scope": "all", "search_mode": "hybrid", "took_ms": 12,
       "total": 3, "items": [{"doc_id": 5, "id": 5, "title": "...", "snippet": "...",
       "score": 87.5, "tags": ["a"], "source": "manual", "owner_id": 1,
       "owner_name": "Alice", "contributed": true, "updated_at": "..."}]}
    """
    started = time.perf_counter()
    query = (query or "").strip()
    top_k = max(1, top_k)

    vec_hits: list[tuple[int, str]] = []
    fts_hits: list[tuple[int, str]] = []
    if query:
        vec_hits = _knn_doc_order(session, query)
        fts_hits = _fts_doc_order(session, query)

    # search_mode：向量路真正可用（嵌入可用 + vec0 可查且未降级）才叫 hybrid
    vec_path_live = bool(query) and get_embedder().mode != "off" and _vec_usable(session)
    search_mode = "hybrid" if vec_path_live else "keyword"

    candidate_ids = {doc_id for doc_id, _ in vec_hits} | {doc_id for doc_id, _ in fts_hits}
    items: list[dict] = []
    if candidate_ids:
        # project_shared：文档分享到了 user 所在项目（与 services.documents 可见性谓词同口径）
        rows = session.execute(
            sa_select(
                Document,
                User.display_name,
                exists(Contribution.id)
                .where(Contribution.doc_id == Document.id)
                .correlate(Document)
                .label("contributed"),
                exists(DocShare.id)
                .where(
                    DocShare.doc_id == Document.id,
                    DocShare.project_id.in_(
                        sa_select(ProjectMember.project_id).where(
                            ProjectMember.user_id == user_id
                        )
                    ),
                )
                .correlate(Document)
                .label("project_shared"),
            )
            .join(User, User.id == Document.owner_id)
            .where(Document.id.in_(candidate_ids))
        ).all()
        docs = {
            d.id: (d, name, bool(c), bool(ps)) for d, name, c, ps in rows
        }

        def _keep(doc_id: int) -> bool:  # doc 级 scope 过滤（§5 隔离规则）
            entry = docs.get(doc_id)
            if entry is None:
                return False
            d, _name, contributed, project_shared = entry
            if scope == "private":
                ok = d.owner_id == user_id
            elif scope == "shared":
                ok = contributed
            else:  # all = 我的私有 + 团队共享 + 分享到我所在的项目
                ok = d.owner_id == user_id or contributed or project_shared
            if ok and tag is not None:  # tag 过滤：tags JSON 数组须包含该 tag
                ok = tag in json.loads(d.tags or "[]")
            return ok

        def _ranked(hits: list[tuple[int, str]]) -> tuple[dict[int, int], dict[int, str]]:
            order = [doc_id for doc_id, _ in hits if _keep(doc_id)]
            ranks = {doc_id: i + 1 for i, doc_id in enumerate(order)}  # 过滤后 doc 级 rank
            best_chunk = {}
            for doc_id, chunk_text_value in hits:
                if doc_id in ranks and doc_id not in best_chunk:
                    best_chunk[doc_id] = chunk_text_value
            return ranks, best_chunk

        vec_ranks, vec_chunk = _ranked(vec_hits)
        fts_ranks, fts_chunk = _ranked(fts_hits)

        merged = set(vec_ranks) | set(fts_ranks)
        scored: list[tuple[float, int, int]] = []
        for doc_id in merged:
            vr, fr = vec_ranks.get(doc_id), fts_ranks.get(doc_id)
            rrf = rrf_score(vr, fr)
            best_rank = min(r for r in (vr, fr) if r is not None)
            scored.append((rrf, best_rank, doc_id))
        scored.sort(key=lambda x: (-x[0], x[1], x[2]))  # rrf 降序，并列取 rank 优/小 id

        for rrf, _best_rank, doc_id in scored[:top_k]:
            d, owner_name, contributed, _project_shared = docs[doc_id]
            vr, fr = vec_ranks.get(doc_id), fts_ranks.get(doc_id)
            if vr is not None and (fr is None or vr <= fr):  # 双路命中取 rank 更优那路
                snippet_src = vec_chunk[doc_id]
            elif fr is not None:
                snippet_src = fts_chunk[doc_id]
            else:  # 理论不可达（merged 非空则至少一路有 rank）
                snippet_src = ""
            items.append(
                {
                    "doc_id": d.id,
                    "id": d.id,  # 前端兼容字段，与 doc_id 同值
                    "title": d.title,
                    "snippet": _snippet(snippet_src),
                    "score": _display_score(rrf),
                    "tags": json.loads(d.tags or "[]"),
                    "source": d.source,
                    "owner_id": d.owner_id,
                    "owner_name": owner_name,
                    "contributed": contributed,
                    "updated_at": d.updated_at,
                }
            )

    # 成长体系：结果组装完成后，命中文档的 owner 记 searched +1（每篇命中一行、
    # 带 doc_id，per-doc 被检索次数可由流水派生）；检索者本人文档不计。
    for item in items:
        if item["owner_id"] != user_id:
            award_points(session, item["owner_id"], "searched", doc_id=item["doc_id"])

    took_ms = int((time.perf_counter() - started) * 1000)
    log_event(
        session,
        "search",
        user_id=user_id,
        detail={
            "query": query,
            "scope": scope,
            "mode": search_mode,
            "hits": len(items),
            "took_ms": took_ms,
        },
    )
    return {
        "query": query,
        "scope": scope,
        "search_mode": search_mode,
        "took_ms": took_ms,
        "total": len(items),
        "items": items,
    }
