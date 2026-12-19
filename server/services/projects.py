"""项目域服务（REST 与后续通道复用；分层与 documents.py 一致）。

隔离规则（与文档域同风格，服务端强制）：
- 一切以认证所得 user.id 为锚点；接口不接受客户端传入的 owner/user_id；
- 非成员一律 404 project_not_found（不泄露项目存在性）；
- 修改 / 解散 / 拉人 / 移除成员仅 owner 可执行：可见（成员）但非 owner →
  403 not_project_owner；
- owner 建项目时自动成为首个成员，且不可退出、不可被移除（403
  owner_quit_forbidden），保证项目恒有所有者；
- 解散项目：project_members 与 doc_shares 由数据库级 ON DELETE CASCADE
  级联清理，文档本身保留。

跨模块依赖：本模块不依赖 services.documents（documents 也不依赖本模块），
两侧各自用 models 显式 join，避免服务间循环引用。
"""
from sqlalchemy import func, or_, text
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from server.services.errors import DomainError
from server.services.events import log_event
from server.services.stats import week_start
from server.db.models import DocShare, Project, ProjectMember, User

NAME_MAX = 64
DESCRIPTION_MAX = 500


# ---------- 字段校验与规范化（ValueError；通道层映射为 invalid_params） ----------

def check_name(v: str) -> str:
    v = v.strip()
    if not 1 <= len(v) <= NAME_MAX:
        raise ValueError(f"项目名需 1~{NAME_MAX} 个字符")
    return v


def check_description(v: str) -> str | None:
    v = v.strip()
    if len(v) > DESCRIPTION_MAX:
        raise ValueError(f"项目描述最长 {DESCRIPTION_MAX} 个字符")
    return v or None  # 空串清洗为 NULL，与 User.post 口径一致


# ---------- 成员谓词 ----------

def is_member(session: Session, project_id: int, user_id: int) -> bool:
    return (
        session.exec(
            select(ProjectMember.id).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        ).first()
        is not None
    )


def visible_project(session: Session, project_id: int, user_id: int) -> Project:
    """项目可见性落地：项目存在且 user 是成员；否则 404（不泄露存在性）。"""
    project = session.get(Project, project_id)
    if project is None or not is_member(session, project_id, user_id):
        raise DomainError(404, "project_not_found", "项目不存在或不可见")
    return project


def _require_owner(session: Session, uid: int, project_id: int) -> Project:
    project = visible_project(session, project_id, uid)
    if project.owner_id != uid:
        raise DomainError(403, "not_project_owner", "仅项目所有者可执行此操作")
    return project


# ---------- 序列化 ----------

def _week_new_updated(session: Session, project_id: int, created_at: str) -> tuple[int, str]:
    """week_new（近 7 天北京时区新分享数）与 updated_at（max(shared_at)，无分享回退 created_at）。"""
    week_new, updated_at = session.execute(
        text(
            "SELECT (SELECT COUNT(*) FROM doc_shares WHERE project_id = :pid "
            "AND date(shared_at, '+8 hours') >= :d0), "
            "(SELECT COALESCE(MAX(shared_at), :created) FROM doc_shares WHERE project_id = :pid)"
        ),
        {"pid": project_id, "d0": week_start(), "created": created_at},
    ).one()
    return int(week_new), str(updated_at)


def _item(
    project: Project,
    owner_name: str,
    uid: int,
    member_count: int,
    doc_count: int,
    week_new: int = 0,
    updated_at: str | None = None,
) -> dict:
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "owner_id": project.owner_id,
        "owner_name": owner_name,
        "is_owner": project.owner_id == uid,
        "member_count": int(member_count),
        "doc_count": int(doc_count),
        "week_new": int(week_new),
        "updated_at": updated_at or project.created_at,
        "created_at": project.created_at,
    }


def _item_of(session: Session, project: Project, uid: int) -> dict:
    owner = session.get(User, project.owner_id)
    member_count = session.exec(
        select(func.count(ProjectMember.id)).where(ProjectMember.project_id == project.id)
    ).one()
    doc_count = session.exec(
        select(func.count(DocShare.id)).where(DocShare.project_id == project.id)
    ).one()
    week_new, updated_at = _week_new_updated(session, project.id, project.created_at)
    return _item(
        project, owner.display_name if owner else "", uid, member_count, doc_count, week_new, updated_at
    )


# ---------- 写流程（DomainError 表达业务失败；事件与写操作同事务） ----------

def create(session: Session, uid: int, *, name: str, description: str | None) -> dict:
    """建项目：owner 自动成为首个成员；返回列表项同构的 item。"""
    project = Project(name=name, description=description, owner_id=uid)
    session.add(project)
    session.flush()
    session.add(ProjectMember(project_id=project.id, user_id=uid, added_by=uid))
    log_event(session, "project_create", user_id=uid, detail={"name": name})
    return _item_of(session, project, uid)


def list_for_user(session: Session, uid: int) -> list[dict]:
    """我创建 + 我加入的项目，created_at 倒序（带成员数 / 文档数 / 周新增 / 最近更新计算列）。"""
    member_count = (
        sa_select(func.count(ProjectMember.id))
        .where(ProjectMember.project_id == Project.id)
        .correlate(Project)
        .scalar_subquery()
    )
    doc_count = (
        sa_select(func.count(DocShare.id))
        .where(DocShare.project_id == Project.id)
        .correlate(Project)
        .scalar_subquery()
    )
    week_new = (
        sa_select(func.count(DocShare.id))
        .where(
            DocShare.project_id == Project.id,
            func.date(DocShare.shared_at, "+8 hours") >= week_start(),
        )
        .correlate(Project)
        .scalar_subquery()
    )
    updated_at = (
        sa_select(func.coalesce(func.max(DocShare.shared_at), Project.created_at))
        .where(DocShare.project_id == Project.id)
        .correlate(Project)
        .scalar_subquery()
    )
    rows = session.execute(
        sa_select(Project, User.display_name, member_count, doc_count, week_new, updated_at)
        .join(User, User.id == Project.owner_id)
        .where(
            or_(
                Project.owner_id == uid,
                Project.id.in_(
                    sa_select(ProjectMember.project_id).where(ProjectMember.user_id == uid)
                ),
            )
        )
        .order_by(Project.created_at.desc(), Project.id.desc())
    ).all()
    return [
        _item(p, owner_name, uid, mc, dc, wn, ua)
        for p, owner_name, mc, dc, wn, ua in rows
    ]


def detail(session: Session, uid: int, project_id: int) -> dict:
    """项目详情 + 成员列表（joined_at 正序，owner 建项目时最先入组）。"""
    project = visible_project(session, project_id, uid)
    owner = session.get(User, project.owner_id)
    doc_count = session.exec(
        select(func.count(DocShare.id)).where(DocShare.project_id == project_id)
    ).one()
    member_rows = session.execute(
        sa_select(User, ProjectMember.joined_at)
        .join(ProjectMember, ProjectMember.user_id == User.id)
        .where(ProjectMember.project_id == project_id)
        .order_by(ProjectMember.joined_at.asc(), ProjectMember.id.asc())
    ).all()
    members = [
        {
            "user_id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "post": u.post or "",
            "is_owner": u.id == project.owner_id,
            "joined_at": joined_at,
        }
        for u, joined_at in member_rows
    ]
    week_new, updated_at = _week_new_updated(session, project_id, project.created_at)
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "owner_id": project.owner_id,
        "owner_name": owner.display_name if owner else "",
        "is_owner": project.owner_id == uid,
        "created_at": project.created_at,
        "doc_count": int(doc_count),
        "week_new": week_new,
        "updated_at": updated_at,
        "members": members,
    }


def update(
    session: Session,
    uid: int,
    project_id: int,
    *,
    name: str | None = None,
    description: str | None = None,
) -> dict:
    """部分更新：仅传入的字段被更新，空更新幂等；仅 owner。"""
    project = _require_owner(session, uid, project_id)
    if name is not None:
        project.name = name
    if description is not None:
        project.description = description
    session.add(project)
    return _item_of(session, project, uid)


def dissolve(session: Session, uid: int, project_id: int) -> None:
    """解散项目：project_members / doc_shares 级联消失（FK CASCADE），文档保留。"""
    project = _require_owner(session, uid, project_id)
    name = project.name
    session.delete(project)
    log_event(session, "project_dissolve", user_id=uid, detail={"name": name})


def add_members(session: Session, uid: int, project_id: int, usernames: list[str]) -> int:
    """批量拉人（仅 owner）：已在项目或用户名=owner 的跳过（幂等）；
    任一用户名不存在 → 400 user_not_found 且全部不加入。返回实际新增数。"""
    project = _require_owner(session, uid, project_id)

    uniq: list[str] = []  # 去重（username 列 NOCASE，比较口径一致）
    seen: set[str] = set()
    for raw in usernames:
        name = (raw or "").strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            uniq.append(name)

    users: list[User] = []
    for name in uniq:  # 先全部解析，任一不存在即整体失败（事务内无写入）
        user = session.exec(select(User).where(User.username == name)).first()
        if user is None:
            raise DomainError(400, "user_not_found", f"用户名不存在: {name}")
        users.append(user)

    added_names: list[str] = []
    for user in users:
        if user.id == project.owner_id:  # owner 本就是成员
            continue
        if is_member(session, project_id, user.id):
            continue
        session.add(ProjectMember(project_id=project_id, user_id=user.id, added_by=uid))
        added_names.append(user.username)

    if added_names:
        session.flush()
        log_event(
            session, "member_add", user_id=uid,
            detail={"project_id": project_id, "usernames": added_names},
        )
    return len(added_names)


def quit(session: Session, uid: int, project_id: int) -> None:
    """成员退出（自己移除自己）；owner 不可退出。"""
    project = visible_project(session, project_id, uid)
    if project.owner_id == uid:
        raise DomainError(403, "owner_quit_forbidden", "项目所有者不能退出项目")
    member = session.exec(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == uid
        )
    ).first()
    session.delete(member)
    log_event(
        session, "member_remove", user_id=uid,
        detail={"project_id": project_id, "user_id": uid, "via": "quit"},
    )


def remove_member(session: Session, uid: int, project_id: int, user_id: int) -> None:
    """移除成员（仅 owner）；移除 owner 自己 → 403（owner 恒在项目内）。"""
    project = _require_owner(session, uid, project_id)
    if user_id == project.owner_id:
        raise DomainError(403, "owner_quit_forbidden", "项目所有者不能被移除")
    member = session.exec(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    ).first()
    if member is None:
        raise DomainError(404, "member_not_found", "该用户不是项目成员")
    session.delete(member)
    log_event(
        session, "member_remove", user_id=uid,
        detail={"project_id": project_id, "user_id": user_id, "via": "remove"},
    )
