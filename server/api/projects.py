"""项目（协作）HTTP 编排层：路由、参数校验、响应形状。

业务逻辑在 services/projects.py（域服务）；项目文档列表复用
services/documents.py 的 doc_select / doc_out（与 /api/documents 同一口径）。
流程级业务失败（project_not_found / not_project_owner / user_not_found …）
由 services 层抛 DomainError，app.py 全局 handler 统一转为
{"detail": {code, message}}。
"""
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, field_validator
from sqlalchemy import func
from sqlalchemy import select as sa_select
from sqlalchemy.orm import aliased
from sqlmodel import Session

from server.api.deps import get_current_user
from server.services import projects as projects_svc
from server.services.documents import doc_out, doc_select
from server.db.models import DocShare, Document, User
from server.db.session import get_session

router = APIRouter(prefix="/projects", tags=["projects"])


class ProjectCreateIn(BaseModel):
    name: str
    description: str | None = None

    @field_validator("name")
    @classmethod
    def _v_name(cls, v: str) -> str:
        return projects_svc.check_name(v)

    @field_validator("description")
    @classmethod
    def _v_description(cls, v: str | None) -> str | None:
        return v if v is None else projects_svc.check_description(v)


class ProjectUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None

    @field_validator("name")
    @classmethod
    def _v_name(cls, v: str | None) -> str | None:
        return v if v is None else projects_svc.check_name(v)

    @field_validator("description")
    @classmethod
    def _v_description(cls, v: str | None) -> str | None:
        return v if v is None else projects_svc.check_description(v)


class MembersAddIn(BaseModel):
    usernames: list[str]


@router.post("", status_code=201)
def create_project(
    payload: ProjectCreateIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    return projects_svc.create(session, user.id, name=payload.name, description=payload.description)


@router.get("")
def list_projects(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    items = projects_svc.list_for_user(session, user.id)
    return {"items": items, "total": len(items)}


@router.get("/{project_id}")
def get_project(
    project_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    return projects_svc.detail(session, user.id, project_id)


@router.put("/{project_id}")
def update_project(
    project_id: int,
    payload: ProjectUpdateIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    return projects_svc.update(
        session, user.id, project_id, name=payload.name, description=payload.description
    )


@router.delete("/{project_id}", status_code=204)
def dissolve_project(
    project_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    projects_svc.dissolve(session, user.id, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{project_id}/members")
def add_members(
    project_id: int,
    payload: MembersAddIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    added = projects_svc.add_members(session, user.id, project_id, payload.usernames)
    return {"added": added}


# 注意路由顺序：/members/me 必须先于 /members/{user_id} 注册，否则 "me" 会被
# 当作 int 路径参数解析（FastAPI 按注册顺序匹配）
@router.delete("/{project_id}/members/me", status_code=204)
def quit_project(
    project_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    projects_svc.quit(session, user.id, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{project_id}/members/{user_id}", status_code=204)
def remove_member(
    project_id: int,
    user_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    projects_svc.remove_member(session, user.id, project_id, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{project_id}/documents")
def list_project_documents(
    project_id: int,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session, scope="function"),
):
    """项目分享文档（成员可见，shared_at 倒序）；条目与 /api/documents 同构（doc_out），
    在八列模板外追加 shared_by_name（分享人姓名，JOIN users）。"""
    projects_svc.visible_project(session, project_id, user.id)  # 非成员 → 404 project_not_found
    total = session.execute(
        sa_select(func.count())
        .select_from(DocShare)
        .where(DocShare.project_id == project_id)
    ).scalar_one()
    sharer = aliased(User)
    rows = session.execute(
        doc_select(user.id)
        .join(DocShare, DocShare.doc_id == Document.id)
        .join(sharer, sharer.id == DocShare.shared_by)
        .where(DocShare.project_id == project_id)
        .order_by(DocShare.shared_at.desc(), DocShare.id.desc())
        .add_columns(sharer.display_name)
    ).all()
    items = []
    for row in rows:
        item = doc_out(*row[:-1])
        item["shared_by_name"] = row[-1]
        items.append(item)
    return {"items": items, "total": total}
