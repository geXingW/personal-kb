"""SQLModel 表模型——十二张业务表的唯一 schema 来源（取代 schema.sql，设计文档 §5）。

- 不使用 ORM 关系导航（relationship）：隔离规则要求显式 join、显式 owner 条件，
  关系导航反而容易隐式越权；
- FTS5 / vec0 虚表（D3 里程碑）不在此定义，届时由嵌入模块以原生 DDL 创建；
- 外键全部 ON DELETE CASCADE（引用式贡献/级联删除的落地前提），
  生效依赖 session.py 在连接级注入 PRAGMA foreign_keys = ON。
"""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow_iso() -> str:
    """毫秒精度 ISO8601 UTC 文本，可按字符串排序。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _fk(target: str) -> Column:
    """带级联删除的外键列（SQLModel 的 foreign_key 参数不支持 ondelete）。"""
    return Column(ForeignKey(target, ondelete="CASCADE"), nullable=False)


class User(SQLModel, table=True):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'member')", name="ck_users_role"),
    )

    id: int | None = Field(default=None, primary_key=True)
    # COLLATE NOCASE：用户名大小写不敏感唯一，登录比较同样按列 collation 生效
    username: str = Field(
        sa_column=Column("username", Text(collation="NOCASE"), nullable=False, unique=True)
    )
    password_hash: str  # bcrypt
    display_name: str
    role: str = Field(default="member")
    post: str | None = None  # 岗位（自助填写；空串清洗为 NULL，输出时归一为 ""）
    created_at: str = Field(default_factory=utcnow_iso)
    disabled_at: str | None = None


class ApiKey(SQLModel, table=True):
    __tablename__ = "api_keys"
    __table_args__ = (Index("idx_api_keys_user", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(sa_column=_fk("users.id"))
    name: str  # 用途备注，如 "Claude Desktop"
    key_prefix: str  # 明文前 12 字符，界面识别用
    key_hash: str = Field(sa_column=Column("key_hash", Text(), nullable=False, unique=True))
    created_at: str = Field(default_factory=utcnow_iso)
    last_used_at: str | None = None
    revoked_at: str | None = None  # 吊销 = 填时间，不物理删（A4）


class Document(SQLModel, table=True):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "content_type IN ('markdown', 'text', 'pdf', 'docx')",
            name="ck_documents_content_type",
        ),
        CheckConstraint(
            "source IN ('manual', 'upload', 'agent')", name="ck_documents_source"
        ),
        Index("idx_documents_owner", "owner_id"),
        Index("idx_documents_updated", "updated_at"),
    )

    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(sa_column=_fk("users.id"))
    title: str
    content: str = ""
    content_type: str = Field(default="markdown")
    source: str = Field(default="manual")
    tags: str = "[]"  # JSON 数组文本
    summary: str = ""
    chunk_count: int = Field(default=0)  # D3 分块后写入；content 变更时置 0
    created_at: str = Field(default_factory=utcnow_iso)
    updated_at: str = Field(default_factory=utcnow_iso)


class Contribution(SQLModel, table=True):
    """引用式共享核心（D2）：一文档最多一条贡献记录（doc_id 唯一），删文档级联消失。"""

    __tablename__ = "contributions"
    __table_args__ = (Index("idx_contributions_owner", "owner_id"),)

    id: int | None = Field(default=None, primary_key=True)
    doc_id: int = Field(sa_column=Column("doc_id", ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True))
    owner_id: int = Field(sa_column=_fk("users.id"))
    shared_at: str = Field(default_factory=utcnow_iso)


class Chunk(SQLModel, table=True):
    __tablename__ = "chunks"
    __table_args__ = (Index("idx_chunks_doc", "doc_id", "seq"),)

    id: int | None = Field(default=None, primary_key=True)  # 与 chunks_vec 同 id（D3）
    doc_id: int = Field(sa_column=_fk("documents.id"))
    seq: int
    text: str


class Event(SQLModel, table=True):
    __tablename__ = "events"
    __table_args__ = (
        Index("idx_events_type_time", "type", "created_at"),
        Index("idx_events_user_time", "user_id", "created_at"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int | None = None  # 绝大多数事件有发起者，留空以防未来匿名事件
    type: str  # register/login/doc_*/contribute/revoke/key_*/search/upload/project_*/member_*/doc_share/doc_unshare/like/unlike
    doc_id: int | None = None
    detail: str = "{}"  # JSON 文本
    created_at: str = Field(default_factory=utcnow_iso)


class Project(SQLModel, table=True):
    """协作项目：owner 创建、多对多成员（project_members），文档可分享进项目（doc_shares）。"""

    __tablename__ = "projects"
    __table_args__ = (Index("idx_projects_owner", "owner_id"),)

    id: int | None = Field(default=None, primary_key=True)
    name: str
    description: str | None = None
    owner_id: int = Field(sa_column=_fk("users.id"))
    created_at: str = Field(default_factory=utcnow_iso)


class ProjectMember(SQLModel, table=True):
    """项目成员（owner 建项目时自动成为首个成员）；删项目/删用户级联清理。"""

    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_members_project_user"),
        Index("idx_project_members_project", "project_id"),
        Index("idx_project_members_user", "user_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    project_id: int = Field(sa_column=_fk("projects.id"))
    user_id: int = Field(sa_column=_fk("users.id"))
    added_by: int = Field(sa_column=_fk("users.id"))
    joined_at: str = Field(default_factory=utcnow_iso)


class DocShare(SQLModel, table=True):
    """文档→项目分享（引用式）：一文档在一项目最多一条；删文档/删项目级联消失。"""

    __tablename__ = "doc_shares"
    __table_args__ = (
        UniqueConstraint("doc_id", "project_id", name="uq_doc_shares_doc_project"),
        Index("idx_doc_shares_doc", "doc_id"),
        Index("idx_doc_shares_project", "project_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    doc_id: int = Field(sa_column=_fk("documents.id"))
    project_id: int = Field(sa_column=_fk("projects.id"))
    shared_by: int = Field(sa_column=_fk("users.id"))
    shared_at: str = Field(default_factory=utcnow_iso)


class DocLike(SQLModel, table=True):
    """文档点赞：一人一文档最多一条（唯一约束），可赞可取消。"""

    __tablename__ = "doc_likes"
    __table_args__ = (
        UniqueConstraint("doc_id", "user_id", name="uq_doc_likes_doc_user"),
        Index("idx_doc_likes_doc", "doc_id"),
        Index("idx_doc_likes_user", "user_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    doc_id: int = Field(sa_column=_fk("documents.id"))
    user_id: int = Field(sa_column=_fk("users.id"))
    created_at: str = Field(default_factory=utcnow_iso)


class PointLedger(SQLModel, table=True):
    """知识分流水（成长体系）：一次加分一行，总积分 = SUM(points)。

    只增不减（撤回贡献 / 取消点赞不扣分，演示语义）；doc_id 记加分归因的
    文档（contribute/share/liked/searched 带值，建档类规则也带），
    per-doc 被检索次数 = COUNT(rule='searched' AND doc_id=X) 可直接派生。
    """

    __tablename__ = "point_ledger"
    __table_args__ = (Index("idx_point_ledger_user_time", "user_id", "created_at"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(sa_column=_fk("users.id"))
    rule: str  # contribute/upload/manual_create/agent_create/share/liked/searched
    points: int
    doc_id: int | None = Field(
        sa_column=Column("doc_id", ForeignKey("documents.id", ondelete="CASCADE"), nullable=True)
    )
    created_at: str = Field(default_factory=utcnow_iso)


class MedalUnlock(SQLModel, table=True):
    """勋章解锁落库：解锁时间戳即成长页 recent_medals 数据源。

    勋章是否解锁由成长服务逐枚实时判定，本表只记录"何时首次达成"；
    (user_id, medal_key) 唯一约束保证落库幂等。
    """

    __tablename__ = "medal_unlocks"
    __table_args__ = (
        UniqueConstraint("user_id", "medal_key", name="uq_medal_unlocks_user_medal"),
        Index("idx_medal_unlocks_user", "user_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(sa_column=_fk("users.id"))
    medal_key: str
    unlocked_at: str = Field(default_factory=utcnow_iso)
