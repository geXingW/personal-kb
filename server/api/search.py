"""智能检索端点（D3）：POST /api/search 混合检索（向量 + 关键词 RRF 融合）。

实现归 server/services/search.py（与 MCP kb_search 工具共用同一服务函数）。
"""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session

from server.api.deps import get_current_user
from server.services.search import hybrid_search
from server.db.models import User
from server.db.session import get_session

router = APIRouter(prefix="/search", tags=["search"])


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=200)  # 空 query 由校验兜底 400
    scope: Literal["all", "private", "shared"] = "all"
    top_k: int = Field(default=5, ge=1, le=20)
    tag: str | None = Field(default=None, max_length=32)


@router.post("")
def search(
    payload: SearchIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    return hybrid_search(
        session,
        user.id,
        payload.query,
        scope=payload.scope,
        top_k=payload.top_k,
        tag=payload.tag,
    )
