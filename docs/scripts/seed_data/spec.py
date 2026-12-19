"""DocSpec：一篇演示文档的全部规格（内容模块产出，plan.py 排期，writer.py 落库）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable


@dataclass
class DocSpec:
    key: str  # 全局唯一，供检索相关度 / 点赞 / 分享表引用
    owner: str  # username
    title: str = ""
    content: str = ""
    content_type: str = "markdown"  # markdown / text / pdf / docx
    source: str = "manual"  # manual / upload / agent
    tags: list[str] = field(default_factory=list)
    topics: tuple[str, ...] = ()  # 检索主题（命中相关度用）
    # 排期策略：today / yesterday / day:N / old / mid / recent / streak / run7 / wd:N
    slot: str = "mid"
    # 共享策略（逗号分隔）：contrib=贡献到共享库；revoke=贡献后撤回；P1=分享到项目；
    # P1!=分享到项目后又移出；例 "contrib,P1" / "P1!,P2" / "contrib,revoke"
    share: str = ""
    pop: int = 5  # 同主题内的检索命中优先级，0 最靠前
    edits: int = 1  # 创建后被编辑的次数（决定 doc_update 事件数）
    tag_edit: bool = False  # 上传件事后补标签（doc_update，content_changed=False）
    ghost_days: int | None = None  # 非 None：创建 N 天后被删除（只留事件，不留文档）
    filename: str = ""  # upload 事件 detail.filename
    night: bool = False  # 强制落在凌晨 0~6 点（月下耕耘）
    builder: Callable[[datetime], None] | None = None  # 模板文档：排期后回填 title / content

    def share_tokens(self) -> list[str]:
        return [t for t in (s.strip() for s in self.share.split(",")) if t]


def doc(key: str, owner: str, title: str, content: str = "", *, tags, **kw) -> DocSpec:
    """DocSpec 的快捷构造（tags 必填；其余字段同名透传）。"""
    return DocSpec(key=key, owner=owner, title=title, content=content, tags=list(tags), **kw)
