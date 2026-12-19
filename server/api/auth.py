"""登录通道（演示账号）+ 当前用户（设计文档 §8.1）。

本版本不内置账号体系：没有注册、密码登录与第三方登录，账号均由 docs/scripts/seed.py 预置，
登录只走演示通道。演示通道放行哪些账号由 server/services/demo_accounts.py 的白名单唯一决定。
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlmodel import Session, select

from server.api.deps import get_current_user
from server.api.errors import api_error
from server.services.demo_accounts import DEMO_DEFAULT_USERNAME, DEMO_USERNAMES
from server.services.events import log_event
from server.services.security import create_access_token
from server.db.models import User
from server.db.session import get_session

router = APIRouter(tags=["auth"])


class DemoLoginIn(BaseModel):
    """请求体整体可省略；username 为空（含纯空白）时落到默认演示账号。

    省略请求体 = 旧前端 / smoke 脚本的调用方式，必须继续可用。
    """

    username: str = ""

    @field_validator("username")
    @classmethod
    def _norm_username(cls, v: str) -> str:
        return v.strip()


def _user_out(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "post": user.post or "",
        "created_at": user.created_at,
    }


@router.post("/auth/demo/login")
def demo_login(
    payload: DemoLoginIn | None = None,
    session: Session = Depends(get_session, scope="function"),
):
    """演示专用通道：为白名单内的演示账号直接签发 token，无需凭证。

    请求体可选：{"username": "lisi"} 切换演示身份；不传或为空则用 DEMO_DEFAULT_USERNAME。
    账号由 docs/scripts/seed.py 预置。
    """
    username = payload.username if payload else ""
    username = username or DEMO_DEFAULT_USERNAME
    # 白名单先于查库：名单外的用户名一律拒绝，走不到下方签发 token 的分支。
    # 匹配是精确的——大小写不同（如 ZhangSan）同样算名单外
    if username not in DEMO_USERNAMES:
        raise api_error(400, "demo_user_forbidden", "仅演示账号支持一键登录，请重新选择")
    user = session.exec(select(User).where(User.username == username)).first()
    if user is None:
        raise api_error(400, "demo_not_initialized", "演示账号未初始化，请先运行 docs/scripts/seed.py")
    if user.disabled_at:
        raise api_error(401, "user_disabled", "账号已被禁用")
    log_event(session, "login", user_id=user.id, detail={"username": user.username, "via": "demo"})
    return {"token": create_access_token(user.id), "user": _user_out(user)}


@router.get("/auth/demo/accounts")
def demo_accounts(session: Session = Depends(get_session, scope="function")):
    """演示身份选择器数据源（免登录）：白名单内、已预置且未禁用的演示账号。

    只暴露姓名与岗位等演示必需字段。结果按 DEMO_USERNAMES 遍历生成——查询只用来
    判断「名单内某账号是否存在且可用」，名单之外的用户不可能进入响应。
    """
    found = {
        user.username.lower(): user
        for user in session.exec(
            # username 列为 COLLATE NOCASE，in_ 的比较同样大小写不敏感
            select(User).where(User.username.in_(DEMO_USERNAMES), User.disabled_at.is_(None))
        ).all()
    }
    accounts = []
    for name in DEMO_USERNAMES:
        user = found.get(name.lower())
        if user is not None:
            accounts.append(
                {
                    "username": name,  # 回传白名单内的规范名，登录时才能通过白名单校验
                    "display_name": user.display_name,
                    "post": user.post or "",
                    "role": user.role,
                }
            )
    return {"default": DEMO_DEFAULT_USERNAME, "accounts": accounts}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return _user_out(user)


class MeUpdateIn(BaseModel):
    post: str

    @field_validator("post")
    @classmethod
    def _v_post(cls, v: str) -> str:
        v = v.strip()
        if len(v) > 64:
            raise ValueError("岗位最长 64 个字符")
        return v


@router.put("/me")
def update_me(
    payload: MeUpdateIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    """自助维护岗位：strip 后空串清洗为 NULL（清空）；≤64 字符。"""
    user.post = payload.post or None
    session.add(user)
    return _user_out(user)
