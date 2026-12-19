"""存量库迁移测试：无 post 列的旧 users 表经 init_db 幂等补列。"""
import sqlite3

from server.db.session import init_db

# 与 post 列引入前完全一致的旧表结构（models.User 历史形态）
_OLD_USERS_DDL = """
CREATE TABLE users (
    id INTEGER NOT NULL PRIMARY KEY,
    username TEXT COLLATE NOCASE NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT DEFAULT 'member' NOT NULL,
    created_at TEXT NOT NULL,
    disabled_at TEXT
)
"""


def _columns(db_path) -> list[str]:
    conn = sqlite3.connect(db_path)
    try:
        return [row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()]
    finally:
        conn.close()


def test_init_db_adds_post_column_to_legacy_users(tmp_path):
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(_OLD_USERS_DDL)
        conn.execute(
            "INSERT INTO users (username, password_hash, display_name, role, created_at)"
            " VALUES ('legacy', 'x', '老用户', 'member', '2026-01-01T00:00:00.000Z')"
        )
        conn.commit()
    finally:
        conn.close()
    assert "post" not in _columns(db_path)

    init_db(db_path)  # 存量库迁移：无 post 则 ALTER TABLE ADD COLUMN

    cols = _columns(db_path)
    assert "post" in cols
    # 老数据行保留、post 为 NULL
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute("SELECT username, post FROM users WHERE username = 'legacy'").fetchone()
    finally:
        conn.close()
    assert row == ("legacy", None)


def test_init_db_migration_idempotent(tmp_path):
    db_path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(_OLD_USERS_DDL)
        conn.commit()
    finally:
        conn.close()
    init_db(db_path)
    init_db(db_path)  # 二次执行不再 ALTER、不报错
    assert _columns(db_path).count("post") == 1


def test_init_db_fresh_db_has_post(tmp_path):
    db_path = str(tmp_path / "fresh.db")
    init_db(db_path)  # 新库走 create_all，post 直接建出
    assert "post" in _columns(db_path)
