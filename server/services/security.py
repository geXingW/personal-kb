"""密码哈希、JWT、API Key 生成与校验（设计文档 §9）。"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from server.config import settings

API_KEY_PREFIX = "kb_sk_"


# ---------- 密码 ----------

def hash_password(password: str) -> str:
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=settings.bcrypt_rounds)
    ).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:  # 哈希格式损坏等，一律视为不匹配
        return False


# ---------- JWT（Web 端） ----------

def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_expire_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> int | None:
    """有效返回 user_id；过期、签名不符、格式错误等任何情形返回 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        return int(payload["sub"])
    except Exception:
        return None


# ---------- API Key（MCP / Agent 端） ----------

def generate_api_key() -> tuple[str, str, str]:
    """返回 (明文, 前 12 字符前缀, SHA-256 hex)。

    明文 = "kb_sk_" + 32 字节随机（urlsafe base64，43 字符），仅创建时产出一次；
    库中只落 prefix 与 hash（A4/§9.2）。
    """
    plaintext = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return plaintext, plaintext[:12], sha256_hex(plaintext)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
