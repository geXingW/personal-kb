"""MCP 通道认证：API Key 校验 middleware + 当前用户 contextvar。

与 api/deps.py::get_current_user 是同一套查库逻辑（sha256_hex 匹配
ApiKey.key_hash、未吊销、用户未禁用、更新 last_used_at），但 middleware
无法使用 FastAPI 依赖注入，故在此以独立 Session 落地（逻辑对齐、不复制端点）。

contextvar 传播链：middleware 里 current_user_id.set(user_id) → call_next →
工具函数内 current_user_id.get()（已实验验证），全程不接受客户端传 user_id。
"""
import contextvars

from fastapi import Request
from sqlmodel import Session, select
from starlette.responses import JSONResponse

from server.services.security import API_KEY_PREFIX, sha256_hex
from server.db.models import ApiKey, User, utcnow_iso
from server.db.session import engine

# 当前请求认证所得 user_id；None = 未认证（工具函数内视为异常）
current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "mcp_current_user_id", default=None
)


def _authenticate_api_key(authorization: str | None) -> tuple[int | None, dict | None]:
    """解析 Authorization: Bearer kb_sk_…，返回 (user_id, None) 或 (None, 错误 detail)。

    detail 结构与 REST 统一错误一致（errors.py / §8.3）。
    """
    if not authorization or not authorization.startswith("Bearer "):
        return None, {"code": "unauthorized", "message": "缺少 Authorization: Bearer 凭证"}
    token = authorization[len("Bearer ") :].strip()
    if not token.startswith(API_KEY_PREFIX):
        return None, {"code": "invalid_api_key", "message": "MCP 通道仅接受 API Key（kb_sk_ 开头）"}

    with Session(engine) as session:
        try:
            key = session.exec(
                select(ApiKey).where(
                    ApiKey.key_hash == sha256_hex(token),
                    ApiKey.revoked_at.is_(None),
                )
            ).first()
            if key is None:
                return None, {"code": "invalid_api_key", "message": "API Key 无效或已吊销"}
            user = session.get(User, key.user_id)
            if user is None or user.disabled_at:
                return None, {"code": "user_disabled", "message": "账号不存在或已被禁用"}
            key.last_used_at = utcnow_iso()
            session.add(key)
            session.commit()
            return user.id, None
        except Exception:
            session.rollback()
            raise


async def mcp_auth_middleware(request: Request, call_next):
    """拦 /mcp 前缀：验证 Bearer API Key 后把 user_id 写入 contextvar。"""
    path = request.url.path
    if (path == "/mcp" or path.startswith("/mcp/")) and request.method != "OPTIONS":
        uid, err = _authenticate_api_key(request.headers.get("authorization"))
        if uid is None:
            return JSONResponse(status_code=401, content={"detail": err})
        current_user_id.set(uid)
    return await call_next(request)
