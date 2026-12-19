"""事件埋点：stats 看板的数据源（设计文档 §5 events 表、§10）。

与业务写操作走同一 Session、同一事务，由请求级依赖统一 commit。
"""
import json

from sqlmodel import Session

from server.db.models import Event

# 本里程碑写入的事件类型（search 自 D3 检索起写入；project_*/member_*/doc_share/doc_unshare/like/unlike 自协作功能起写入）
EVENT_TYPES = {
    "register", "login", "key_create", "key_revoke",
    "doc_create", "doc_update", "doc_delete", "contribute", "revoke",
    "upload", "search",
    "project_create", "project_dissolve", "member_add", "member_remove",
    "doc_share", "doc_unshare", "like", "unlike",
}


def log_event(
    session: Session,
    event_type: str,
    user_id: int | None = None,
    doc_id: int | None = None,
    detail: dict | None = None,
) -> None:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"未登记的事件类型: {event_type}")
    session.add(
        Event(
            user_id=user_id,
            type=event_type,
            doc_id=doc_id,
            detail=json.dumps(detail or {}, ensure_ascii=False),
        )
    )
