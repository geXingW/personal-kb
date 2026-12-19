"""用户搜索 HTTP 编排层：仅本系统注册用户，字段白名单（username/display_name/post）。

搜索范围就是 users 表（钉钉自动建号同样落库）；keyword 对工号与姓名做
模糊匹配（SQLite LIKE 对 ASCII 大小写不敏感，与 username 列 NOCASE 一致），
排除已禁用账号，按工号排序。业务简单，查询直接在本层完成（风格对齐 auth.py）。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from server.api.deps import get_current_user
from server.services.documents import like_escape
from server.db.models import User
from server.db.session import get_session

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/search")
def search_users(
    keyword: str = Query("", max_length=200),
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    kw = keyword.strip()
    if not kw:
        return {"items": [], "total": 0}

    pattern = "%" + like_escape(kw) + "%"
    cond = and_(
        or_(
            User.username.like(pattern, escape="\\"),
            User.display_name.like(pattern, escape="\\"),
        ),
        User.disabled_at.is_(None),
    )
    total = session.execute(sa_select(func.count()).select_from(User).where(cond)).scalar_one()
    rows = session.exec(select(User).where(cond).order_by(User.username).limit(limit)).all()
    items = [
        {"username": u.username, "display_name": u.display_name, "post": u.post or ""}
        for u in rows
    ]
    return {"items": items, "total": total}
