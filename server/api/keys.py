"""API Key 管理：创建（明文仅返回一次）/ 列表 / 吊销（设计文档 §8.1、A4）。"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlmodel import Session, select

from server.api.deps import get_current_user
from server.api.errors import api_error
from server.services.events import log_event
from server.services.security import generate_api_key
from server.db.models import ApiKey, User, utcnow_iso
from server.db.session import get_session

router = APIRouter(prefix="/keys", tags=["keys"])


class KeyCreateIn(BaseModel):
    name: str  # 用途备注，如 "Claude Desktop"

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 64:
            raise ValueError("备注名需 1~64 个字符")
        return v


def _key_out(key: ApiKey) -> dict:
    return {
        "id": key.id,
        "name": key.name,
        "key_prefix": key.key_prefix,
        "created_at": key.created_at,
        "last_used_at": key.last_used_at,
        "revoked_at": key.revoked_at,
    }


@router.get("")
def list_keys(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    keys = session.exec(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.id.desc())
    ).all()
    return {"items": [_key_out(k) for k in keys]}


@router.post("", status_code=201)
def create_key(
    payload: KeyCreateIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    plaintext, prefix, key_hash = generate_api_key()
    key = ApiKey(user_id=user.id, name=payload.name, key_prefix=prefix, key_hash=key_hash)
    session.add(key)
    session.flush()
    log_event(
        session, "key_create", user_id=user.id,
        detail={"key_id": key.id, "name": payload.name, "key_prefix": prefix},
    )
    return {**_key_out(key), "key": plaintext}  # 明文仅此一次返回


@router.delete("/{key_id}")
def revoke_key(
    key_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    # 隔离规则：非本人的密钥视同不存在，404
    key = session.exec(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user.id)
    ).first()
    if key is None:
        raise api_error(404, "not_found", "密钥不存在")
    if key.revoked_at is None:
        key.revoked_at = utcnow_iso()
        session.add(key)
        log_event(
            session, "key_revoke", user_id=user.id,
            detail={"key_id": key.id, "key_prefix": key.key_prefix},
        )
    return _key_out(key)  # 重复吊销幂等：返回当前状态，不重复记事件
