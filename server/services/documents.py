"""文档域核心逻辑（REST 与 MCP 两通道复用；无 HTTP / MCP 概念依赖）。

分层约定：跨通道复用的领域逻辑（字段校验、隔离查询、序列化、文件解析、
写流程）在本层；HTTP 编排（路由、Pydantic 模型、错误码映射、响应形状）在
api/documents.py，MCP 编排在 mcp_server/tools.py。流程级业务失败抛
DomainError（not_found / forbidden / already_contributed …），字段级校验抛
ValueError，均由通道层各自映射错误码。

隔离规则（设计文档 §5，服务端强制）：一切读写以认证所得 user.id 为锚点：
owner 本人，或文档已在共享库（contributions），或文档分享到了 user 所在的
项目（doc_shares × project_members）；不可见 → not_found（不泄露他人资源
存在性）；可见但非 owner 的写操作 → forbidden；接口不接受任何客户端传入
的 owner/user_id。

查询约定：单实体走 SQLModel 的 select/exec；带计算列（owner_name/contributed）
的多列查询走 SQLAlchemy 原生 select + session.execute。
"""
import json
from io import BytesIO

from docx import Document as DocxDocument
from pypdf import PdfReader
from sqlalchemy import exists, func, or_, select as sa_select
from sqlmodel import Session, select

from server.services.errors import DomainError
from server.services.events import log_event
from server.services.growth import award_points
from server.services.search import purge_document_index, reindex_document
from server.db.models import (
    Contribution,
    DocLike,
    DocShare,
    Document,
    Project,
    ProjectMember,
    User,
    utcnow_iso,
)

MAX_TAGS = 20
MAX_CONTENT_CHARS = 1_000_000
SUMMARY_CHARS = 120  # §6：V1 摘要 = 首块前 120 字；未分块时等价于正文前 120 字

UPLOAD_EXT_CONTENT_TYPES = {
    "txt": "text",
    "md": "markdown",
    "markdown": "markdown",
    "pdf": "pdf",
    "docx": "docx",
}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


# ---------- 字段校验与规范化（ValueError；通道层映射为 invalid_params） ----------

def check_title(v: str) -> str:
    v = v.strip()
    if not 1 <= len(v) <= 200:
        raise ValueError("标题需 1~200 个字符")
    return v


def normalize_tags(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for t in tags:
        t = t.strip()
        if not t:
            continue
        if len(t) > 32:
            raise ValueError("单个标签最长 32 个字符")
        if t not in seen:
            seen.add(t)
            out.append(t)
    if len(out) > MAX_TAGS:
        raise ValueError(f"标签最多 {MAX_TAGS} 个")
    return out


def summary(content: str) -> str:
    return content.strip()[:SUMMARY_CHARS]


# ---------- 隔离查询与序列化 ----------

def shared_exists():
    """"已在共享库"谓词：EXISTS (SELECT … FROM contributions WHERE doc_id = documents.id)。

    correlate(Document)：子查询只关联外层 documents；否则 doc_select 显式
    LEFT JOIN contributions 后，EXISTS 会把 contributions 也自动关联掉而失去 FROM。
    """
    return exists(Contribution.id).where(Contribution.doc_id == Document.id).correlate(Document)


def project_shared_exists(user_id: int):
    """"已分享到我所在项目"谓词：EXISTS (doc_shares ⋈ project_members WHERE user_id = …)。

    与 shared_exists 同为可见性析取支；correlate(Document) 理由同上。
    """
    return (
        exists(DocShare.id)
        .where(
            DocShare.doc_id == Document.id,
            DocShare.project_id.in_(
                sa_select(ProjectMember.project_id).where(ProjectMember.user_id == user_id)
            ),
        )
        .correlate(Document)
    )


def visible_condition(user_id: int):
    """可见性完整谓词：owner ∨ 已贡献 ∨ 分享到我所在项目（三处消费保持同口径）。"""
    return or_(Document.owner_id == user_id, shared_exists(), project_shared_exists(user_id))


def _shared_projects_json():
    """doc_out.shared_projects 的聚合子查询：JSON 文本 [{"id","name"},…]（无分享为 '[]'）。"""
    return (
        sa_select(
            func.json_group_array(func.json_object("id", Project.id, "name", Project.name))
        )
        .select_from(DocShare)
        .join(Project, Project.id == DocShare.project_id)
        .where(DocShare.doc_id == Document.id)
        .correlate(Document)
        .scalar_subquery()
    )


def doc_select(user_id: int):
    """文档 + 作者名/岗位 + 已贡献标记 + 共享时间 + 点赞/项目分享计算列 的八列查询模板。

    contributions.doc_id 唯一（一文档最多一条），LEFT JOIN 不放大行数；
    like_count / liked_by_me / shared_projects 均为相关标量子查询，按行计算；
    第八列 User.post 供 doc_out.owner_post（条目展示作者岗位）。
    """
    return (
        sa_select(
            Document,
            User.display_name,
            shared_exists().label("contributed"),
            Contribution.shared_at,
            sa_select(func.count(DocLike.id))
            .where(DocLike.doc_id == Document.id)
            .correlate(Document)
            .scalar_subquery()
            .label("like_count"),
            exists(DocLike.id)
            .where(DocLike.doc_id == Document.id, DocLike.user_id == user_id)
            .correlate(Document)
            .label("liked_by_me"),
            _shared_projects_json().label("shared_projects"),
            User.post,
        )
        .join(User, User.id == Document.owner_id)
        .outerjoin(Contribution, Contribution.doc_id == Document.id)
    )


def fetch_visible_doc(session: Session, doc_id: int, user_id: int):
    """隔离规则落地：owner / 已贡献 / 分享到我所在项目 才可见。

    返回 (Document, owner_name, contributed, shared_at, like_count, liked_by_me,
    shared_projects_json, owner_post) 八元组或 None（与 doc_select 列序一致，
    可直接 doc_out(*row)）。
    """
    row = session.execute(
        doc_select(user_id).where(Document.id == doc_id, visible_condition(user_id))
    ).first()
    if row is None:
        return None
    return row


def doc_out(
    doc: Document,
    owner_name: str,
    contributed,
    shared_at: str | None,
    like_count: int = 0,
    liked_by_me: bool = False,
    shared_projects: str | None = "[]",
    owner_post: str | None = None,
    with_content: bool = False,
) -> dict:
    out = {
        "id": doc.id,
        "owner_id": doc.owner_id,
        "owner_name": owner_name,
        "owner_post": owner_post,
        "title": doc.title,
        "content_type": doc.content_type,
        "source": doc.source,
        "tags": json.loads(doc.tags),
        "summary": doc.summary,
        "chunk_count": doc.chunk_count,
        "contributed": bool(contributed),
        "shared_at": shared_at,
        "like_count": int(like_count or 0),
        "liked_by_me": bool(liked_by_me),
        "shared_projects": json.loads(shared_projects or "[]"),
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }
    if with_content:
        out["content"] = doc.content
    return out


def like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_conditions(
    uid: int,
    scope: str,
    keyword: str | None,
    tag: str | None,
    source: str | None,
    project_id: int | None = None,
):
    """列表过滤条件（scope 隔离 + 筛选），返回 SQLAlchemy 条件列表。

    project_id 非空时按"该项目的分享文档"过滤（成员校验由调用方先做，此处
    只负责文档集），scope 条件被其取代；keyword/tag/source 筛选仍叠加生效。
    """
    conds = []
    if project_id is not None:
        conds.append(
            Document.id.in_(sa_select(DocShare.doc_id).where(DocShare.project_id == project_id))
        )
    elif scope == "mine":
        conds.append(Document.owner_id == uid)
    elif scope == "shared":
        conds.append(shared_exists())
    else:  # all = 我的私有 + 团队共享 + 分享到我所在的项目（与检索默认范围一致）
        conds.append(visible_condition(uid))
    if keyword:  # D3 换 FTS5 前先用 LIKE（默认决策：标题+正文），% _ \ 转义
        kw = "%" + like_escape(keyword.strip()) + "%"
        conds.append(
            or_(
                Document.title.like(kw, escape="\\"),
                Document.content.like(kw, escape="\\"),
            )
        )
    if tag:  # tags 为 JSON 数组文本，用 SQLite json_each 表值函数精确匹配
        je = func.json_each(Document.tags).table_valued("value")
        conds.append(exists(sa_select(1).select_from(je).where(je.c.value == tag.strip())))
    if source:
        conds.append(Document.source == source)
    return conds


# ---------- 文件解析（上传通道用，纯逻辑；解析失败抛 ValueError/解析库异常） ----------

def decode_text(data: bytes) -> str:
    """文本文件解码：utf-8 优先，失败退回 gbk（Windows 常见中文编码），均失败按非法文件。"""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("gbk")
    except UnicodeDecodeError as e:
        raise ValueError("文本文件无法按 utf-8/gbk 解码") from e


def extract_pdf(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def extract_docx(data: bytes) -> str:
    doc = DocxDocument(BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs)


# ---------- 写流程（两通道共用的领域服务；DomainError 表达业务失败） ----------

def create(
    session: Session,
    owner_id: int,
    *,
    title: str,
    content: str,
    content_type: str,
    tags: list[str],
    source: str,
):
    """建档 + 索引 + doc_create 事件（REST 手动录入 source=manual / MCP 写入 source=agent）。

    title/tags 由通道层校验后传入；返回 fetch_visible_doc 结果（doc_select 八元组）。
    成长体系：按 source 分发知识分（manual→+5 / agent→+3 / upload→+8）。
    注意上传流程不走本函数（api/documents.py::upload_document 自行建档），
    upload 规则在此分发只为兜底未来复用，一次动作不会双加分。
    """
    doc = Document(
        owner_id=owner_id,
        title=title,
        content=content,
        content_type=content_type,
        source=source,
        tags=json.dumps(tags, ensure_ascii=False),
        summary=summary(content),
    )
    session.add(doc)
    session.flush()
    reindex_document(session, doc)  # D3：分块+嵌入+写索引（同事务，通道层统一 commit）
    log_event(
        session, "doc_create", user_id=owner_id, doc_id=doc.id,
        detail={"title": title, "source": source},
    )
    rule = {"manual": "manual_create", "agent": "agent_create", "upload": "upload"}.get(
        source, "manual_create"
    )
    award_points(session, owner_id, rule, doc_id=doc.id)
    return fetch_visible_doc(session, doc.id, owner_id)


def update(
    session: Session,
    uid: int,
    doc_id: int,
    *,
    title: str | None = None,
    content: str | None = None,
    tags: list[str] | None = None,
):
    """部分更新：仅传入的字段被更新，空更新幂等（不碰 updated_at、不记事件）；
    content 变更自动重建检索索引。字段已由通道层校验。返回 fetch_visible_doc 八元组。"""
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    if doc.owner_id != uid:
        raise DomainError(403, "forbidden", "仅文档所有者可修改")

    changed = False
    content_changed = False
    if title is not None:
        doc.title = title
        changed = True
    if content is not None:
        doc.content = content
        doc.summary = summary(content)
        changed = True
        content_changed = True
    if tags is not None:
        doc.tags = json.dumps(tags, ensure_ascii=False)
        changed = True

    if changed:
        doc.updated_at = utcnow_iso()
        session.add(doc)
        if content_changed:  # D3：content 变更 → 幂等重建索引（内部先 purge），chunk_count 写实际值
            reindex_document(session, doc)
        log_event(
            session, "doc_update", user_id=uid, doc_id=doc_id,
            detail={"title": title or doc.title, "content_changed": content_changed},
        )
    return found


def delete(session: Session, uid: int, doc_id: int) -> None:
    """硬删除（A7）：contributions / chunks 由 ON DELETE CASCADE 级联清理；
    两张虚表（chunks_vec / chunks_fts）不参与级联，删除前显式清索引（D3）。"""
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc, contributed = found[0], bool(found[2])
    if doc.owner_id != uid:
        raise DomainError(403, "forbidden", "仅文档所有者可删除")

    title, was_contributed = doc.title, contributed
    purge_document_index(session, doc_id)
    session.delete(doc)
    log_event(
        session, "doc_delete", user_id=uid, doc_id=doc_id,
        detail={"title": title, "was_contributed": was_contributed},
    )


def contribute(session: Session, uid: int, doc_id: int) -> str:
    """贡献到团队共享库（引用式）；返回 shared_at。重复贡献明确报错，Agent 可据错误码纠正。"""
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    if doc.owner_id != uid:
        raise DomainError(403, "forbidden", "仅文档所有者可贡献")

    dup = session.exec(
        select(Contribution).where(Contribution.doc_id == doc_id)
    ).first()
    if dup:
        raise DomainError(400, "already_contributed", "文档已在团队共享库中")

    contribution = Contribution(doc_id=doc_id, owner_id=uid, shared_at=utcnow_iso())
    session.add(contribution)
    log_event(session, "contribute", user_id=uid, doc_id=doc_id, detail={"title": doc.title})
    award_points(session, uid, "contribute", doc_id=doc_id)  # 成长体系：贡献 +10
    return contribution.shared_at


def revoke(session: Session, uid: int, doc_id: int) -> str:
    """撤回贡献（文档私有化，他人即不可见）；返回原 shared_at。未贡献时报错。"""
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    if doc.owner_id != uid:
        raise DomainError(403, "forbidden", "仅文档所有者可撤回贡献")

    contribution = session.exec(
        select(Contribution).where(Contribution.doc_id == doc_id)
    ).first()
    if contribution is None:  # 默认决策：撤回不存在的贡献明确报错
        raise DomainError(400, "not_contributed", "该文档未贡献到共享库")

    shared_at = contribution.shared_at
    session.delete(contribution)
    log_event(session, "revoke", user_id=uid, doc_id=doc_id, detail={"title": doc.title})
    return shared_at


# ---------- 点赞（可见即可赞；一人一文档唯一约束，重复幂等） ----------

def _like_count(session: Session, doc_id: int) -> int:
    return session.exec(
        select(func.count(DocLike.id)).where(DocLike.doc_id == doc_id)
    ).one()


def like(session: Session, uid: int, doc_id: int) -> tuple[bool, int]:
    """点赞（幂等）：可见即可赞；返回 (liked=True, like_count)。仅首次插入记 like 事件。"""
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    existing = session.exec(
        select(DocLike.id).where(DocLike.doc_id == doc_id, DocLike.user_id == uid)
    ).first()
    if existing is None:
        session.add(DocLike(doc_id=doc_id, user_id=uid))
        session.flush()
        log_event(session, "like", user_id=uid, doc_id=doc_id, detail={"title": doc.title})
        if doc.owner_id != uid:  # 成长体系：被赞者 +2（自赞不给分，防刷）
            award_points(session, doc.owner_id, "liked", doc_id=doc_id)
    return True, _like_count(session, doc_id)


def unlike(session: Session, uid: int, doc_id: int) -> tuple[bool, int]:
    """取消点赞（幂等）：返回 (liked=False, like_count)。仅实际移除记 unlike 事件。"""
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    existing = session.exec(
        select(DocLike).where(DocLike.doc_id == doc_id, DocLike.user_id == uid)
    ).first()
    if existing is not None:
        session.delete(existing)
        session.flush()
        log_event(session, "unlike", user_id=uid, doc_id=doc_id, detail={"title": doc.title})
    return False, _like_count(session, doc_id)


# ---------- 项目分享（文档 owner 把文档分享进自己所在的项目） ----------

def _member_of(session: Session, project_id: int, user_id: int) -> bool:
    return (
        session.exec(
            select(ProjectMember.id).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        ).first()
        is not None
    )


def share_to_project(session: Session, uid: int, doc_id: int, project_id: int) -> bool:
    """分享文档到项目：权限 = 文档 owner 且该项目成员。

    返回 True=新分享（201）/ False=已分享（幂等 200）。
    404 not_found（文档不可见）/ project_not_found（项目不存在或非成员）；
    可见但非 owner → 403 forbidden。
    """
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    project = session.get(Project, project_id)
    if project is None or not _member_of(session, project_id, uid):
        raise DomainError(404, "project_not_found", "项目不存在或不可见")
    if doc.owner_id != uid:
        raise DomainError(403, "forbidden", "仅文档所有者可分享到项目")

    existing = session.exec(
        select(DocShare.id).where(DocShare.doc_id == doc_id, DocShare.project_id == project_id)
    ).first()
    if existing is not None:
        return False
    session.add(DocShare(doc_id=doc_id, project_id=project_id, shared_by=uid, shared_at=utcnow_iso()))
    log_event(
        session, "doc_share", user_id=uid, doc_id=doc_id,
        detail={"project_id": project_id, "title": doc.title},
    )
    award_points(session, uid, "share", doc_id=doc_id)  # 成长体系：新分享 +5（幂等重分享不加）
    return True


def unshare_from_project(session: Session, uid: int, doc_id: int, project_id: int) -> None:
    """撤销项目分享：权限 = 文档 owner 或 项目 owner；未分享 → 404 not_shared。

    撤销即失效：项目其他成员对该文档的可见性即时收回（文档与点赞保留）。
    """
    found = fetch_visible_doc(session, doc_id, uid)
    if found is None:
        raise DomainError(404, "not_found", "文档不存在或不可见")
    doc = found[0]
    project = session.get(Project, project_id)
    if project is None:
        raise DomainError(404, "project_not_found", "项目不存在")
    if doc.owner_id != uid and project.owner_id != uid:
        raise DomainError(403, "forbidden", "仅文档所有者或项目所有者可撤销分享")

    share = session.exec(
        select(DocShare).where(DocShare.doc_id == doc_id, DocShare.project_id == project_id)
    ).first()
    if share is None:
        raise DomainError(404, "not_shared", "该文档未分享到该项目")
    session.delete(share)
    log_event(
        session, "doc_unshare", user_id=uid, doc_id=doc_id,
        detail={"project_id": project_id, "title": doc.title},
    )
