"""请求级依赖：Session + 双通道认证（设计文档 §9.1）。

JWT 与 Bearer API Key 都解析为 User 模型实例（user.id 为唯一锚点），
端点此后的一切查询只使用认证所得的 user.id，绝不信任客户端参数。
"""
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session, select

from server.api.errors import api_error
from server.services.security import API_KEY_PREFIX, decode_access_token, sha256_hex
from server.db.models import ApiKey, User, utcnow_iso
from server.db.session import get_session

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session, scope="function"),
) -> User:
    """解析 Authorization: Bearer …，返回 User 实例；失败一律 401（§8.3）。"""
    if credentials is None:
        raise api_error(401, "unauthorized", "缺少 Authorization: Bearer 凭证")

    token = credentials.credentials

    # 通道一：API Key（kb_sk_ 前缀），MCP / Agent 使用
    if token.startswith(API_KEY_PREFIX):
        key = session.exec(
            select(ApiKey).where(ApiKey.key_hash == sha256_hex(token), ApiKey.revoked_at.is_(None))
        ).first()
        if key is None:
            raise api_error(401, "invalid_api_key", "API Key 无效或已吊销")
        user = session.get(User, key.user_id)
        if user is None or user.disabled_at:
            raise api_error(401, "user_disabled", "账号不存在或已被禁用")
        key.last_used_at = utcnow_iso()
        session.add(key)
        return user

    # 通道二：JWT（Web 端）
    user_id = decode_access_token(token)
    if user_id is None:
        raise api_error(401, "unauthorized", "JWT 无效或已过期")
    user = session.get(User, user_id)
    if user is None or user.disabled_at:
        raise api_error(401, "unauthorized", "用户不存在或已被禁用")
    return user
