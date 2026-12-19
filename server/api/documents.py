"""文档 CRUD 与贡献（引用式共享）——HTTP 编排层。

业务逻辑在 services/documents.py（REST 与 MCP 两通道复用）：本层只做路由、
参数校验（Pydantic）、错误码映射与响应形状。流程级业务失败（not_found /
forbidden / already_contributed …）由 services 层抛 DomainError，app.py 的全局
handler 统一转为 {"detail": {code, message}}（§8.3）。
"""
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, text
from sqlalchemy import select as sa_select
from sqlmodel import Session

from server.api.deps import get_current_user
from server.api.errors import api_error
from server.services import documents
from server.services import projects as projects_svc
from server.services.documents import (
    MAX_CONTENT_CHARS,
    MAX_UPLOAD_BYTES,
    UPLOAD_EXT_CONTENT_TYPES,
    check_title,
    decode_text,
    doc_out,
    doc_select,
    extract_docx,
    extract_pdf,
    fetch_visible_doc,
    list_conditions,
    normalize_tags,
    summary,
)
from server.services.events import log_event
from server.services.growth import award_points
from server.services.search import reindex_document
from server.services.stats import week_start
from server.db.models import Document, User
from server.db.session import get_session

router = APIRouter(prefix="/documents", tags=["documents"])


class DocumentCreateIn(BaseModel):
    title: str
    content: str = Field(default="", max_length=MAX_CONTENT_CHARS)
    content_type: Literal["markdown", "text"] = "markdown"  # pdf/docx 只经上传产生
    tags: list[str] = []

    @field_validator("title")
    @classmethod
    def _v_title(cls, v: str) -> str:
        return check_title(v)

    @field_validator("tags")
    @classmethod
    def _v_tags(cls, v: list[str]) -> list[str]:
        return normalize_tags(v)


class DocumentUpdateIn(BaseModel):
    title: str | None = None
    content: str | None = Field(default=None, max_length=MAX_CONTENT_CHARS)
    tags: list[str] | None = None

    @field_validator("title")
    @classmethod
    def _v_title(cls, v: str | None) -> str | None:
        return v if v is None else check_title(v)

    @field_validator("tags")
    @classmethod
    def _v_tags(cls, v: list[str] | None) -> list[str] | None:
        return v if v is None else normalize_tags(v)


class DocShareIn(BaseModel):
    project_id: int


@router.get("")
def list_documents(
    scope: Literal["mine", "shared", "all"] = "mine",
    keyword: str | None = Query(None, max_length=200),
    tag: str | None = Query(None, max_length=32),
    source: Literal["manual", "upload", "agent"] | None = None,  # 原型 fSrc 筛选
    project_id: int | None = Query(None),  # 项目文档过滤（非成员 → 404 project_not_found）
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    if project_id is not None:
        projects_svc.visible_project(session, project_id, user.id)  # 非成员 404（不泄露存在性）
    conds = list_conditions(user.id, scope, keyword, tag, source, project_id)
    total = session.execute(
        sa_select(func.count()).select_from(Document).where(*conds)
    ).scalar_one()
    rows = session.execute(
        doc_select(user.id)
        .where(*conds)
        .order_by(Document.updated_at.desc(), Document.id.desc())
        .limit(size)
        .offset((page - 1) * size)
    ).all()
    items = [doc_out(*row) for row in rows]
    body = {"items": items, "total": total, "page": page, "size": size}
    if scope == "shared":  # 原型共享库页角标：近 7 天（北京时区）新贡献数，其他 scope 不含此键
        body["week_new"] = session.execute(
            text(
                "SELECT COUNT(*) FROM contributions "
                "WHERE date(shared_at, '+8 hours') >= :d0"
            ),
            {"d0": week_start()},
        ).scalar_one()
    return body


@router.post("", status_code=201)
def create_document(
    payload: DocumentCreateIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    found = documents.create(
        session, user.id,
        title=payload.title, content=payload.content,
        content_type=payload.content_type, tags=payload.tags, source="manual",
    )
    return doc_out(*found, with_content=True)


# ---------- 文件上传（D6） ----------

@router.post("/upload", status_code=201)
def upload_document(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    """multipart 上传：仅抽文本建档（解析库不执行内容），V1 不做 MIME 双校验。"""
    raw_name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    ext = raw_name.rsplit(".", 1)[-1].lower() if "." in raw_name else ""
    content_type = UPLOAD_EXT_CONTENT_TYPES.get(ext)
    if content_type is None:
        raise api_error(400, "invalid_file_type", "仅支持 txt/md/markdown/pdf/docx 文件")

    data = file.file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise api_error(413, "file_too_large", "文件大小不能超过 10MB")

    try:
        if content_type == "pdf":
            text = extract_pdf(data)
        elif content_type == "docx":
            text = extract_docx(data)
        else:
            text = decode_text(data)
    except ValueError as e:  # decode_text 显式抛出（utf-8/gbk 均失败）
        raise api_error(400, "invalid_file_type", str(e))
    except Exception:  # 解析库抛错（损坏的 pdf/docx 等）统一按非法文件处理
        raise api_error(400, "invalid_file_type", "文件解析失败，可能已损坏")

    content = text.strip()
    if not content:
        raise api_error(400, "invalid_params", "未能从文件中抽取到文本内容")

    title_raw = raw_name.rsplit(".", 1)[0] if "." in raw_name else raw_name
    try:
        title = check_title(title_raw)
    except ValueError as e:
        raise api_error(400, "invalid_params", str(e))

    # 不走 documents.create：上传只记 upload 事件（§10 趋势曲线按
    # doc_create + upload 求和，若两事件都记会把上传文档算两倍）；
    # 成长体系 upload +8 同理在本端点记（一次动作不双加分）
    doc = Document(
        owner_id=user.id,
        title=title,
        content=content,
        content_type=content_type,
        source="upload",
        tags="[]",
        summary=summary(content),
    )
    session.add(doc)
    session.flush()
    reindex_document(session, doc)  # D3：上传内容同样进检索索引
    log_event(
        session, "upload", user_id=user.id, doc_id=doc.id,
        detail={"title": title, "source": "upload", "filename": raw_name},
    )
    award_points(session, user.id, "upload", doc_id=doc.id)
    found = fetch_visible_doc(session, doc.id, user.id)
    return doc_out(*found, with_content=True)


@router.get("/{doc_id}")
def get_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    found = fetch_visible_doc(session, doc_id, user.id)
    if found is None:
        raise api_error(404, "not_found", "文档不存在或不可见")
    return doc_out(*found, with_content=True)


@router.put("/{doc_id}")
def update_document(
    doc_id: int,
    payload: DocumentUpdateIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    found = documents.update(
        session, user.id, doc_id,
        title=payload.title, content=payload.content, tags=payload.tags,
    )
    return doc_out(*found, with_content=True)


@router.delete("/{doc_id}")
def delete_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    documents.delete(session, user.id, doc_id)
    return {"ok": True, "id": doc_id}


@router.post("/{doc_id}/contribute", status_code=201)
def contribute_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    shared_at = documents.contribute(session, user.id, doc_id)
    return {"doc_id": doc_id, "shared_at": shared_at}


@router.delete("/{doc_id}/contribute")
def revoke_contribution(
    doc_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    shared_at = documents.revoke(session, user.id, doc_id)
    return {"ok": True, "doc_id": doc_id, "shared_at": shared_at}


# ---------- 点赞（可赞可取消，均幂等） ----------


@router.post("/{doc_id}/like")
def like_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    liked, count = documents.like(session, user.id, doc_id)
    return {"liked": liked, "like_count": count}


@router.delete("/{doc_id}/like")
def unlike_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    liked, count = documents.unlike(session, user.id, doc_id)
    return {"liked": liked, "like_count": count}


# ---------- 项目分享（文档 → 项目，多对多） ----------


@router.post("/{doc_id}/shares")
def share_document(
    doc_id: int,
    payload: DocShareIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    created = documents.share_to_project(session, user.id, doc_id, payload.project_id)
    # 已分享幂等返回 200，同响应体；新分享 201
    if created:
        return JSONResponse(
            status_code=201, content={"doc_id": doc_id, "project_id": payload.project_id}
        )
    return {"doc_id": doc_id, "project_id": payload.project_id}


@router.delete("/{doc_id}/shares/{project_id}", status_code=204)
def unshare_document(
    doc_id: int,
    project_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    documents.unshare_from_project(session, user.id, doc_id, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
