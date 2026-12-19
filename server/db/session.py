"""engine 与会话管理。

- 每请求一个 Session（db/session.py::get_session），成功统一 commit、异常回滚；
  **commit 必须在响应发出前完成**：FastAPI 0.118+ 默认把 yield 依赖的收尾排在响应发出
  之后——客户端拿到 200 时数据还没提交，「写完立刻读」会读到旧数据（登录后首个请求
  401 被弹回登录页的根因），提交失败也无人知晓。故端点一律写
  `Depends(get_session, scope="function")`，由 tests/test_session_scope.py 守卫；
- SQLite 两个必须显式处理的 PRAGMA 在连接事件里注入：
  foreign_keys（级联删除的前提，SQLite 默认关闭）与 busy_timeout（WAL 下写竞争兜底）；
- journal_mode=WAL 写入 db 文件头后持久，init_db 里用一条裸连接设置一次；
- sqlite-vec 扩展在每条连接（engine 池连接 + get_connection 裸连接）上加载，
  失败置模块级 VEC_ENABLED=False 并向 stderr 打一条警告，进程内全部走降级
  （不建 chunks_vec 虚表，检索纯 FTS）；FTS5 为 SQLite 内建，始终可用；
- 虚表 DDL（chunks_fts / chunks_vec）在 init_db 里幂等创建（models.py 不定义虚表）；
- get_connection：直连 sqlite3 的原始连接，供测试/维护直查（不经过被测代码路径，
  断言更可信），生产代码一律走 Session。
"""
import sqlite3
import sys
import threading
from pathlib import Path

from sqlalchemy import Engine, event
from sqlmodel import Session, SQLModel, create_engine

from server.config import settings
from server.db import models  # noqa: F401  # create_all 需要模型类先注册

# FTS5 中文 bigram 预处理方案（D3）：text 列存 bigramify 后的串，unicode61 分词
FTS_DDL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5("
    "text, doc_id UNINDEXED, chunk_id UNINDEXED, tokenize='unicode61')"
)


def vec_ddl() -> str:
    return (
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec "
        f"USING vec0(embedding float[{settings.embed_dim}])"
    )


# None=尚未探测；True/False=已探测结果。失败只警告一次。
VEC_ENABLED: bool | None = None
_vec_warned = False
_vec_lock = threading.Lock()


def _warn_once(message: str) -> None:
    global _vec_warned
    if not _vec_warned:
        _vec_warned = True
        print(f"[personalkb] {message}", file=sys.stderr)


def _load_vec_extension(conn: sqlite3.Connection) -> bool:
    """把 sqlite-vec 加载进单条连接；失败置 VEC_ENABLED=False（进程级降级）。"""
    global VEC_ENABLED
    if VEC_ENABLED is False:  # 已降级，快速返回
        return False
    try:
        import sqlite_vec

        conn.enable_load_extension(True)
        conn.load_extension(sqlite_vec.loadable_path())
        conn.enable_load_extension(False)
        VEC_ENABLED = True
        return True
    except Exception as e:  # noqa: BLE001 —— 未安装/加载失败均降级
        if VEC_ENABLED is not False:
            VEC_ENABLED = False
            _warn_once(f"sqlite-vec 加载失败，向量检索降级为纯关键词: {e}")
        return False


def vec_available() -> bool:
    """进程内是否可用 sqlite-vec（首次调用在内存库上探测，结果全局缓存）。"""
    global VEC_ENABLED
    if VEC_ENABLED is None:
        with _vec_lock:
            if VEC_ENABLED is None:
                conn = sqlite3.connect(":memory:")
                try:
                    _load_vec_extension(conn)
                finally:
                    conn.close()
    return bool(VEC_ENABLED)


def _make_engine(db_path: str) -> Engine:
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},  # FastAPI 同步端点跑在线程池
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragma(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA busy_timeout = 30000")
        cursor.close()
        _load_vec_extension(dbapi_conn)  # 每条池连接都要加载（失败进程级降级）

    return engine


engine = _make_engine(settings.db_path)


def get_session():
    """请求级依赖：成功 commit（业务写与事件埋点同事务），异常回滚。

    须以 `Depends(get_session, scope="function")` 声明，见模块说明。
    """
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def _ensure_users_post_column(conn: sqlite3.Connection) -> None:
    """存量库迁移：users 表无 post 列则补建（幂等；create_all 不会 ALTER 既有表）。"""
    cols = [row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()]
    if cols and "post" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN post TEXT")
        _warn_once("users 表已补充 post 列（存量库迁移）")


def init_db(db_path: str | None = None) -> None:
    """建库 + 建表 + 虚表 + 存量列迁移（metadata.create_all 与 DDL 均幂等）。"""
    path = db_path or settings.db_path
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if path == settings.db_path:
        SQLModel.metadata.create_all(engine)
    else:
        tmp = _make_engine(path)
        SQLModel.metadata.create_all(tmp)
        tmp.dispose()

    conn = sqlite3.connect(path)  # WAL 是库文件级属性，单独一条连接设置
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(FTS_DDL)
        if _load_vec_extension(conn):
            try:
                conn.execute(vec_ddl())
            except Exception as e:  # noqa: BLE001 —— vec0 建表失败同样降级
                global VEC_ENABLED
                VEC_ENABLED = False
                _warn_once(f"chunks_vec 虚表创建失败，向量检索降级为纯关键词: {e}")
        _ensure_users_post_column(conn)
        conn.commit()
    finally:
        conn.close()


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    """原始 sqlite3 连接（测试/维护直查用），同样加载 vec 扩展。"""
    conn = sqlite3.connect(db_path or settings.db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _load_vec_extension(conn)
    return conn
