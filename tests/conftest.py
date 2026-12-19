"""pytest 公共夹具。

关键点：环境变量必须在导入 server 模块**之前**设置（config.Settings 导入时读取），
因此本文件顶部先设 env、后 import。
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="personalkb-test-")
os.environ["KB_DB_PATH"] = str(Path(_TMP) / "test.db")
os.environ["KB_JWT_SECRET"] = "test-secret-0123456789abcdef0123456789abcdef"
os.environ["KB_BCRYPT_ROUNDS"] = "4"  # 测试提速
os.environ["KB_EMBED_BACKEND"] = "fake"  # 词袋哈希向量：不依赖网络与重库，双路召回仍可验证
# 测试进程按「网络部署」配置跑：代码默认只监听回环（127.0.0.1），那时 MCP SDK 会拦掉非回环 Host；
# 部署场景（经域名 / 内网 IP 访问 /mcp）由 test_mcp 的回归用例守着，必须在非回环配置下验证才成立。
# 本机默认值的用例见 test_mcp.py 的 TestListenHost。
os.environ["KB_HOST"] = "0.0.0.0"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from server.db.models import User  # noqa: E402
from server.db.session import engine, get_connection, init_db  # noqa: E402
from server.services.events import log_event  # noqa: E402
from server.services.security import create_access_token, hash_password  # noqa: E402
from app import app  # noqa: E402  # 入口在仓库根 app.py


@pytest.fixture(scope="session")
def client():
    init_db()
    with TestClient(app) as c:  # with 语法触发 lifespan（含 init_db，幂等）
        yield c


@pytest.fixture(autouse=True)
def clean_db(client):
    """每个测试开始前清空全部表，保证用例独立（外键级联，从 users 一删到底）。

    两张虚表不参与外键级联，必须显式清：且 SQLite INTEGER PRIMARY KEY 全表
    清空后 rowid 从 1 重来，残留向量行会与新 chunk rowid 撞 UNIQUE。
    chunks_vec 在降级环境可能不存在，try/except 兜底。
    """
    conn = get_connection()
    try:
        conn.execute("DELETE FROM chunks_fts")
        try:
            conn.execute("DELETE FROM chunks_vec")
        except Exception:  # noqa: BLE001 —— vec0 虚表不存在（降级）时跳过
            pass
        conn.execute("DELETE FROM chunks")
        conn.execute("DELETE FROM medal_unlocks")
        conn.execute("DELETE FROM point_ledger")
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM users")
        conn.commit()
    finally:
        conn.close()
    yield


@pytest.fixture
def register(client, clean_db):
    """直连建库创建用户并签发 token（注册接口已下线）。

    显式依赖 clean_db，保证建号发生在清库之后；返回结构 {token, user}
    与原注册接口一致，下游 user_a / auth_a 等夹具无需改动。
    A1 规则同步落地：库内第一个用户为 admin，其余 member。
    """

    def _register(username: str, password: str = "pass123456", display_name: str | None = None):
        with Session(engine) as session:
            user_count = session.exec(select(func.count(User.id))).one()
            user = User(
                username=username,
                password_hash=hash_password(password),
                display_name=display_name or username,
                role="admin" if user_count == 0 else "member",
            )
            session.add(user)
            session.flush()  # 回填 id，供埋点引用
            log_event(session, "register", user_id=user.id, detail={"username": user.username})
            session.commit()
            session.refresh(user)  # 取 default_factory 生成的 created_at
        return {
            "token": create_access_token(user.id),
            "user": {
                "id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
                "created_at": user.created_at,
            },
        }

    return _register


@pytest.fixture
def user_a(register):
    return register("alice", display_name="Alice")


@pytest.fixture
def user_b(register):
    return register("bob", display_name="Bob")


@pytest.fixture
def auth_a(user_a):
    return {"Authorization": f"Bearer {user_a['token']}"}


@pytest.fixture
def auth_b(user_b):
    return {"Authorization": f"Bearer {user_b['token']}"}


@pytest.fixture
def read_events():
    """直连测试库读取事件表，验证埋点。"""

    def _read(event_type: str | None = None) -> list[dict]:
        conn = get_connection()
        try:
            if event_type:
                rows = conn.execute(
                    "SELECT * FROM events WHERE type = ? ORDER BY id", (event_type,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM events ORDER BY id").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    return _read
