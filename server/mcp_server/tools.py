"""10 个 kb_* MCP 工具（设计文档 §8.2；mcp 2.x 的 MCPServer）。

约定：
- 一切以认证 middleware 写入 contextvar 的 user_id 为锚点（§5 隔离规则），
  禁止客户端传 user_id/owner_id；拿不到 user_id 即认证异常，直接报错；
- 业务逻辑复用 services/documents.py 领域服务与 services/search.py 三契约函数
  （import 复用，不复制粘贴）；数据库 Session 手动管理：成功 commit、
  异常 rollback；
- 业务错误统一 raise ToolError，message 为 JSON 文本
  {"code": ..., "message": ...}（客户端 is_error=True，错误码与 REST §8.3 对齐）；
  services 层抛的 DomainError 由 _biz 装饰器统一转换。
"""
import functools
import json
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import func
from sqlalchemy import select as sa_select
from sqlmodel import Session

from server.services import documents
from server.services.documents import (
    MAX_CONTENT_CHARS,
    check_title,
    doc_out,
    doc_select,
    fetch_visible_doc,
    list_conditions,
    normalize_tags,
)
from server.services.errors import DomainError
from server.services.search import hybrid_search
from server.services.stats import personal_overview
from server.db.models import Document
from server.db.session import engine
from server.mcp_server.auth import current_user_id

mcp_server = MCPServer("PersonalKB", version="0.1.0")

OWNER_HINT = "操作对象是当前 API Key 所有者的知识库"


def _biz_error(code: str, message: str) -> ToolError:
    """业务错误统一形态：ToolError + JSON message（错误码与 REST §8.3 一致）。"""
    return ToolError(json.dumps({"code": code, "message": message}, ensure_ascii=False))


def _biz(fn):
    """services 领域服务的 DomainError → ToolError（JSON message），错误码与 REST 对齐。"""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except DomainError as e:
            raise _biz_error(e.code, e.message) from e

    return wrapper


def _doc_out_for_agent(doc_row, with_content: bool = True) -> dict:
    """doc_out 的 MCP 版：补 doc_id 别名（§8.2 工具返回约定，Agent 侧主定位键）。"""
    out = doc_out(*doc_row, with_content=with_content)
    out["doc_id"] = out["id"]
    return out


def _current_uid() -> int:
    uid = current_user_id.get()
    if uid is None:  # 认证 middleware 未写入：认证异常，不属于任何业务分支
        raise _biz_error("unauthorized", "认证上下文缺失，无法识别当前用户")
    return uid


@contextmanager
def _session():
    """工具级 Session：成功 commit（业务写与事件埋点同事务），异常回滚。"""
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


# ---------- 检索 ----------


@mcp_server.tool(
    name="kb_search",
    description=f"混合检索（关键词+向量 RRF 融合）。{OWNER_HINT}；"
    "scope=all 我的+团队共享 / private 仅我的 / shared 仅团队共享。返回命中列表（含 doc_id）。",
)
def kb_search(query: str, scope: str = "all", top_k: int = 5, tag: str | None = None) -> dict:
    uid = _current_uid()
    query = (query or "").strip()
    if not 1 <= len(query) <= 200:
        raise _biz_error("invalid_params", "query 需为 1~200 个字符")
    if scope not in ("all", "private", "shared"):
        raise _biz_error("invalid_params", "scope 仅支持 all/private/shared")
    if not 1 <= top_k <= 20:
        raise _biz_error("invalid_params", "top_k 需在 1~20 之间")
    with _session() as session:
        return hybrid_search(session, uid, query, scope, top_k, tag)


# ---------- 写入 ----------


@mcp_server.tool(
    name="kb_add_document",
    description=f"新增一篇 markdown 文档（source 自动记 agent）。{OWNER_HINT}。返回文档详情（含 doc_id）。",
)
@_biz
def kb_add_document(title: str, content: str, tags: list[str] | None = None) -> dict:
    uid = _current_uid()
    try:
        title = check_title(title)
        tags = normalize_tags(tags or [])
    except ValueError as e:
        raise _biz_error("invalid_params", str(e))
    if len(content) > MAX_CONTENT_CHARS:
        raise _biz_error("invalid_params", f"content 最长 {MAX_CONTENT_CHARS} 个字符")
    with _session() as session:
        return _doc_out_for_agent(
            documents.create(
                session, uid,
                title=title, content=content,
                content_type="markdown", tags=tags, source="agent",  # §8.2：MCP 通道写入 source 自动记 agent
            )
        )


_ROLE_LABELS = {"user": "用户", "assistant": "助手", "system": "系统"}


@mcp_server.tool(
    name="kb_save_conversation",
    description=f"把一段对话格式化为 markdown 存入知识库（演示主打）。{OWNER_HINT}。"
    'messages 为 [{"role": "user|assistant|system", "content": "…"}]，'
    "每条消息渲染为二级标题（用户/助手/系统）+ 内容。返回文档详情（含 doc_id）。",
)
@_biz
def kb_save_conversation(title: str, messages: list[dict], tags: list[str] | None = None) -> dict:
    uid = _current_uid()
    try:
        title = check_title(title)
        tags = normalize_tags(tags or [])
    except ValueError as e:
        raise _biz_error("invalid_params", str(e))
    if not messages:
        raise _biz_error("invalid_params", "messages 不能为空")

    parts: list[str] = [f"# {title}"]
    for i, m in enumerate(messages):
        if (
            not isinstance(m, dict)
            or m.get("role") not in _ROLE_LABELS
            or not isinstance(m.get("content"), str)
        ):
            raise _biz_error(
                "invalid_params",
                f"messages[{i}] 需包含合法 role（user/assistant/system）与文本 content",
            )
        parts += ["", f"## {_ROLE_LABELS[m['role']]}", "", m["content"]]
    content = "\n".join(parts) + "\n"

    with _session() as session:
        return _doc_out_for_agent(
            documents.create(
                session, uid,
                title=title, content=content,
                content_type="markdown", tags=tags, source="agent",
            )
        )


# ---------- 读取与列表 ----------


@mcp_server.tool(
    name="kb_get_document",
    description=f"按 doc_id 读取文档全文+元信息+分块数。{OWNER_HINT}；"
    "不可见（他人私有）与不存在同样报错，不泄露存在性。",
)
def kb_get_document(doc_id: int) -> dict:
    uid = _current_uid()
    with _session() as session:
        found = fetch_visible_doc(session, doc_id, uid)
        if found is None:
            raise _biz_error("not_found", "文档不存在或不可见")
        return _doc_out_for_agent(found)


@mcp_server.tool(
    name="kb_list_documents",
    description=f"文档列表。{OWNER_HINT}；scope=private 仅本人的文档 / shared 团队共享库，"
    "支持 keyword（标题+正文）/tag 过滤与 offset 分页。返回 items（含 doc_id、title、summary）+ total。",
)
def kb_list_documents(
    scope: str = "private",
    keyword: str | None = None,
    tag: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    uid = _current_uid()
    if scope not in ("private", "shared"):
        raise _biz_error("invalid_params", "scope 仅支持 private/shared")
    if not 1 <= limit <= 100:
        raise _biz_error("invalid_params", "limit 需在 1~100 之间")
    if offset < 0:
        raise _biz_error("invalid_params", "offset 需为非负整数")
    with _session() as session:
        # scope 映射：MCP 的 private → 列表层的 mine（owner 条件语义），shared 同名
        conds = list_conditions(
            uid, "mine" if scope == "private" else "shared", keyword, tag, None
        )
        total = session.execute(
            sa_select(func.count()).select_from(Document).where(*conds)
        ).scalar_one()
        rows = session.execute(
            doc_select(uid)
            .where(*conds)
            .order_by(Document.updated_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        items = [_doc_out_for_agent(row, with_content=False) for row in rows]
        return {"items": items, "total": total, "limit": limit, "offset": offset}


# ---------- 更新 / 删除 ----------


@mcp_server.tool(
    name="kb_update_document",
    description=f"更新文档，仅传入的字段被更新（空更新幂等）；content 变更自动重建检索索引。{OWNER_HINT}，仅文档所有者可改。",
)
@_biz
def kb_update_document(
    doc_id: int, title: str | None = None, content: str | None = None, tags: list[str] | None = None
) -> dict:
    uid = _current_uid()
    try:
        if title is not None:
            title = check_title(title)
        if tags is not None:
            tags = normalize_tags(tags)
    except ValueError as e:
        raise _biz_error("invalid_params", str(e))
    if content is not None and len(content) > MAX_CONTENT_CHARS:
        raise _biz_error("invalid_params", f"content 最长 {MAX_CONTENT_CHARS} 个字符")

    with _session() as session:
        return _doc_out_for_agent(
            documents.update(session, uid, doc_id, title=title, content=content, tags=tags)
        )


@mcp_server.tool(
    name="kb_delete_document",
    description=f"硬删除文档（同时清空检索索引；已贡献则级联撤回共享）。{OWNER_HINT}，仅文档所有者可删。",
)
@_biz
def kb_delete_document(doc_id: int) -> dict:
    uid = _current_uid()
    with _session() as session:
        documents.delete(session, uid, doc_id)
        return {"ok": True, "doc_id": doc_id}


# ---------- 贡献 / 撤回 ----------


@mcp_server.tool(
    name="kb_contribute_document",
    description=f"把文档贡献到团队共享库（全员可检索可见）。{OWNER_HINT}，仅文档所有者可贡献；重复贡献会报错。",
)
@_biz
def kb_contribute_document(doc_id: int) -> dict:
    uid = _current_uid()
    with _session() as session:
        shared_at = documents.contribute(session, uid, doc_id)
        return {"doc_id": doc_id, "shared_at": shared_at}


@mcp_server.tool(
    name="kb_revoke_contribution",
    description=f"把文档撤出团队共享库（私有化，他人即不可见）。{OWNER_HINT}，仅文档所有者可撤回；未贡献时报错。",
)
@_biz
def kb_revoke_contribution(doc_id: int) -> dict:
    uid = _current_uid()
    with _session() as session:
        shared_at = documents.revoke(session, uid, doc_id)
        return {"ok": True, "doc_id": doc_id, "shared_at": shared_at}


# ---------- 统计 ----------


@mcp_server.tool(
    name="kb_stats",
    description=f"知识库统计：文档数 / 贡献数 / 近 30 天检索次数。{OWNER_HINT}。",
)
def kb_stats() -> dict:
    uid = _current_uid()
    with _session() as session:
        return personal_overview(session, uid)
