"""成长体系 HTTP 编排层：知识分 / 等级 / 勋章墙（原型 v2 成长体系屏）。

响应组装在 services/growth.py（growth_overview：勋章实时判定 + 解锁落库
+ 掩码序列化），本层只做路由与认证；GET /me 为写读路径（新解锁勋章落库
取 unlocked_at 时间戳），由请求级依赖统一 commit。
"""
from fastapi import APIRouter, Depends
from sqlmodel import Session

from server.api.deps import get_current_user
from server.services.growth import growth_overview
from server.db.models import User
from server.db.session import get_session

router = APIRouter(prefix="/growth", tags=["growth"])


@router.get("/me")
def my_growth(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    """当前用户的成长总览：总积分、等级、17 枚勋章、最近 3 枚解锁、规则表。"""
    return growth_overview(session, user.id)
