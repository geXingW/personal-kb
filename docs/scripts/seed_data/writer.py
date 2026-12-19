"""落库：按时间线回放写业务表 → 批量写事件与积分流水 → 建档索引 → 触发勋章落库。

复用后端逻辑（不复制业务代码）：
- 建档索引用 server.services.search.reindex_document；
- 积分规则表用 server.services.growth.RULES（分值与日上限），流水的产生条件与
  services/documents.py 里各写流程调用 award_points 的位置一一对应，只是时间随事件回填；
- 勋章不直接插表：对每个用户调用 growth_overview 触发判定落库；
- 密钥默认用 generate_api_key（明文即弃，只落前缀与哈希）；内置演示密钥按明文算出同一套前缀与哈希入库，
  密码用 hash_password 存占位密码的哈希。
"""
from __future__ import annotations

import json
import os
import time
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import insert, text
from sqlmodel import Session, select

from server.db.models import (
    ApiKey, Contribution, DocLike, DocShare, Document, Event, PointLedger, Project, ProjectMember, User,
)
from server.services.embeddings import get_embedder
from server.services.growth import RULES, growth_overview
from server.services.search import reindex_document
from server.services.security import generate_api_key, hash_password, sha256_hex

from .accounts import DEMO_PASSWORD, KEYS, PROJECT_BY_ID, USERS, USER_BY_NAME
from .plan import Action, Plan
from .textutil import plain_summary
from .timeutil import TZ_BJ, iso

CREATE_RULE = {"manual": "manual_create", "agent": "agent_create", "upload": "upload"}
PROGRESS_EVERY = 20  # 建档进度：每 20 篇输出一行


class _Ledger:
    """知识分流水累积器：口径与 growth.award_points 一致（日上限按北京当日同 rule 计数），时间随事件回填。"""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.capped: dict[tuple[int, str, str], int] = defaultdict(int)

    def award(self, uid: int, rule: str, doc_id: int | None, at) -> None:  # at: datetime
        cap = RULES[rule]["daily_cap"]
        if cap is not None:
            key = (uid, rule, at.astimezone(TZ_BJ).strftime("%Y-%m-%d"))
            if self.capped[key] >= cap:
                return  # 达日上限静默跳过（与 award_points 返回 None 同义）
            self.capped[key] += 1
        self.rows.append({
            "user_id": uid, "rule": rule, "points": RULES[rule]["points"],
            "doc_id": doc_id, "created_at": iso(at),
        })


def tune_embedder_threads() -> str:
    """预热嵌入模型，并在真实模型下把 torch 线程数调高（默认 4 线程逐文档编码偏慢）。返回后端模式。"""
    embedder = get_embedder()
    if embedder.mode == "real":
        try:
            import torch

            torch.set_num_threads(max(4, min(os.cpu_count() or 4, 12)))
        except Exception:  # noqa: BLE001 —— 线程数只是性能项，调不了就按默认跑
            pass
    return embedder.mode


def _lag(seq: int) -> timedelta:
    """积分流水相对事件的微小延迟（同事务内紧跟事件，毫秒级，随 seq 确定性变化）。"""
    return timedelta(milliseconds=300 + (seq * 37) % 600)


def write_plan(session: Session, plan: Plan, log=print) -> dict[str, int]:
    started = time.perf_counter()
    hashes = {u.username: hash_password(DEMO_PASSWORD) for u in USERS}  # 占位密码：密码登录已下线
    t_hash = time.perf_counter()

    users: dict[str, User] = {}
    docs: dict[str, Document] = {}
    projects: dict[str, Project] = {}
    keys: dict[int, ApiKey] = {}
    liked: set[tuple[int, int]] = set()
    contributions: dict[int, Contribution] = {}
    proj_members: dict[tuple[str, str], ProjectMember] = {}
    shares: dict[tuple[str, str], DocShare] = {}
    share_day: dict[tuple[int, str], int] = defaultdict(int)  # share 规则的日上限计数（与 award_points 同口径）
    events: list[dict] = []
    ghost_events: list[dict] = []  # 幽灵文档的事件行：文档 id 在回放结束后统一分配
    ledger = _Ledger()

    session.execute(text("PRAGMA synchronous = OFF"))  # 种子期间放宽落盘策略，结束前恢复

    for a in plan.actions:
        _apply(session, a, plan, hashes, users, docs, projects, keys, liked, contributions,
               proj_members, shares, share_day, events, ghost_events, ledger)

    # 幽灵文档（创建后已删除）的事件 doc_id：排在现存文档之后，保证不与现存文档撞号
    ghost_base = max((d.id for d in docs.values()), default=0)
    ghost_order = plan.ghost_keys
    ghost_id = {k: ghost_base + 1 + i for i, k in enumerate(ghost_order)}
    for row in ghost_events:
        row["doc_id"] = ghost_id[row.pop("_ghost")]
    events.extend(ghost_events)
    events.sort(key=lambda r: r["created_at"])  # 事件 id 按时间递增

    # 勋章分两批判定落库（都走成长服务 growth_overview，不直接插表）：
    # 第一批在此刻——业务表已回放完、事件与积分流水还没写入，只有文档 / 贡献 / 分享 / 项目 / 密钥类勋章成立；
    # 第二批在文末——事件与流水写入后，连续沉淀 / 凌晨活动 / 热门文档 / 旧识重逢等才成立。
    # 这样成长页的「最近解锁」自然落在后一批（坚持不懈、月下耕耘、旧识重逢……），
    # 而不是所有勋章同一毫秒落库、按自增 id 挑出「破土而出」这种最早达成的。
    for user in sorted(users.values(), key=lambda u: u.id):
        growth_overview(session, user.id)
    session.flush()

    t_replay = time.perf_counter()
    session.execute(insert(Event), events)
    session.execute(insert(PointLedger), ledger.rows)
    session.commit()
    t_bulk = time.perf_counter()

    # ---------- 建档索引（分块 + 嵌入 + FTS / 向量），每 20 篇一行进度 ----------
    mode = tune_embedder_threads()
    t_model = time.perf_counter()
    log(f"[seed] 密码哈希 {t_hash - started:.1f}s · 回放写业务表 {t_replay - t_hash:.1f}s · 事件 / 流水批量写入 "
        f"{t_bulk - t_replay:.1f}s · 嵌入模型就绪 {t_model - t_bulk:.1f}s（累计 {t_model - started:.1f}s）")
    ordered = sorted(docs.values(), key=lambda d: d.id)
    n_chunks = 0
    for i, doc in enumerate(ordered, 1):
        n_chunks += reindex_document(session, doc)
        if i % PROGRESS_EVERY == 0 or i == len(ordered):
            session.commit()
            log(f"[seed] 建档索引 {i}/{len(ordered)} 篇 · 累计 {time.perf_counter() - started:.1f}s · 嵌入后端 {mode}")

    # ---------- 勋章第二批：事件与流水已写入，再逐用户调用一次成长总览，补落库其余勋章 ----------
    for user in sorted(users.values(), key=lambda u: u.id):
        growth_overview(session, user.id)
    session.commit()

    session.execute(text("PRAGMA synchronous = NORMAL"))  # 恢复落盘策略
    session.execute(text("PRAGMA wal_checkpoint(PASSIVE)"))
    session.commit()

    counts = {"events": len(events), "point_ledger": len(ledger.rows), "chunks": n_chunks}
    for table in ("users", "documents", "contributions", "projects", "project_members", "doc_shares",
                  "doc_likes", "api_keys", "medal_unlocks"):
        counts[table] = session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
    return counts


def _apply(
    session: Session, a: Action, plan: Plan, hashes: dict[str, str], users: dict[str, User],
    docs: dict[str, Document], projects: dict[str, Project], keys: dict[int, ApiKey],
    liked: set[tuple[int, int]], contributions: dict[int, Contribution],
    proj_members: dict[tuple[str, str], ProjectMember], shares: dict[tuple[str, str], DocShare],
    share_day: dict[tuple[int, str], int], events: list[dict], ghost_events: list[dict], ledger: _Ledger,
) -> None:
    t, ref = a.type, a.ref
    uid = users[a.user].id if a.user in users else None  # register 事件：账号此刻才创建
    doc = docs.get(a.doc) if a.doc else None
    doc_id = doc.id if doc is not None else None  # 先取好：删除并 flush 后实例不可再访问属性
    ghost = a.doc is not None and plan.specs[a.doc].ghost_days is not None

    if t == "register":
        spec = USER_BY_NAME[a.user]
        user = User(
            username=spec.username, password_hash=hashes[spec.username], display_name=spec.display_name,
            role=spec.role, post=spec.post, created_at=iso(a.at),
        )
        session.add(user)
        session.flush()
        users[a.user] = user
    elif t in ("doc_create", "upload"):
        spec = plan.specs[a.doc]
        created = plan.docs[a.doc].created
        row = Document(
            owner_id=uid, title=spec.title, content=spec.content, content_type=spec.content_type,
            source=spec.source, tags=json.dumps(spec.tags, ensure_ascii=False),
            summary=plain_summary(spec.content, spec.title),
            created_at=iso(created), updated_at=iso(created),
        )
        session.add(row)
        session.flush()
        docs[a.doc] = doc = row
        doc_id = row.id
        ledger.award(uid, CREATE_RULE[spec.source], row.id, a.at + _lag(a.seq))
    elif t == "doc_update":
        assert doc is not None
        doc.updated_at = iso(a.at)
        session.add(doc)
    elif t == "doc_delete":
        row = docs.pop(a.doc)
        session.delete(row)  # 级联清理分块 / 贡献（与线上一致）
        session.flush()
        session.expunge(row)  # SQLite 会复用 rowid：先移出身份映射，避免与后续新行撞号告警
        # 线上删除文档会级联删掉它的积分流水（doc_id 外键）；这里流水是攒到最后批量写的，同样要去掉
        ledger.rows = [r for r in ledger.rows if r["doc_id"] != doc_id]
    elif t == "contribute":
        assert doc is not None
        row = Contribution(doc_id=doc.id, owner_id=uid, shared_at=iso(a.at))
        session.add(row)
        session.flush()
        contributions[doc.id] = row
        ledger.award(uid, "contribute", doc.id, a.at + _lag(a.seq))
    elif t == "revoke":
        assert doc is not None
        row = contributions.pop(doc.id)
        session.delete(row)
        session.flush()
        session.expunge(row)
    elif t == "like":
        assert doc is not None
        if (doc.id, uid) not in liked:
            session.add(DocLike(doc_id=doc.id, user_id=uid, created_at=iso(a.at)))
            session.flush()
            liked.add((doc.id, uid))
            if doc.owner_id != uid:  # 自赞不给分
                ledger.award(doc.owner_id, "liked", doc.id, a.at + _lag(a.seq))
    elif t == "unlike":
        assert doc is not None
        row = session.exec(select(DocLike).where(DocLike.doc_id == doc.id, DocLike.user_id == uid)).first()
        if row is not None:
            session.delete(row)
            session.flush()
            session.expunge(row)
            liked.discard((doc.id, uid))
    elif t == "doc_share":
        assert doc is not None
        project = projects[ref["pid"]]
        day = (uid, a.at.astimezone(TZ_BJ).strftime("%Y-%m-%d"))
        if share_day[day] < RULES["share"]["daily_cap"]:
            row = DocShare(doc_id=doc.id, project_id=project.id, shared_by=uid, shared_at=iso(a.at))
            session.add(row)
            session.flush()
            shares[(a.doc, ref["pid"])] = row
            share_day[day] += 1
            ledger.award(uid, "share", doc.id, a.at + _lag(a.seq))
        a.detail["project_id"] = project.id
    elif t == "doc_unshare":
        assert doc is not None
        row = shares.pop((a.doc, ref["pid"]))
        a.detail["project_id"] = row.project_id
        session.delete(row)
        session.flush()
        session.expunge(row)
    elif t == "project_create":
        spec = PROJECT_BY_ID[ref["pid"]]
        project = Project(name=spec.name, description=spec.description, owner_id=uid, created_at=iso(a.at))
        session.add(project)
        session.flush()
        projects[ref["pid"]] = project
        member = ProjectMember(project_id=project.id, user_id=uid, added_by=uid, joined_at=iso(a.at))
        session.add(member)
        proj_members[(ref["pid"], a.user)] = member
    elif t == "project_dissolve":
        project = projects.pop(ref["pid"])
        session.delete(project)  # 成员与分享引用由数据库级联清理
        session.flush()
        session.expunge(project)
        for key in [k for k in shares if k[1] == ref["pid"]]:  # 被级联删掉的行：移出身份映射，后续新行会复用 rowid
            session.expunge(shares.pop(key))
        for key in [k for k in proj_members if k[0] == ref["pid"]]:
            session.expunge(proj_members.pop(key))
    elif t == "member_add":
        project = projects[ref["pid"]]
        a.detail["project_id"] = project.id
        for name in a.detail["usernames"]:
            member = ProjectMember(project_id=project.id, user_id=users[name].id, added_by=uid, joined_at=iso(a.at))
            session.add(member)
            proj_members[(ref["pid"], name)] = member
    elif t == "member_remove":
        project = projects[ref["pid"]]
        member = proj_members.pop((ref["pid"], ref["member"]))
        a.detail["project_id"] = project.id
        a.detail["user_id"] = member.user_id
        session.delete(member)
        session.flush()
        session.expunge(member)
    elif t == "key_create":
        spec = KEYS[ref["key_index"]]
        if ref["plaintext"]:
            # 内置演示密钥：明文是公开的，但入库口径不变——与 generate_api_key 一样只落前 12 字符前缀与 SHA-256
            prefix, key_hash = ref["plaintext"][:12], sha256_hex(ref["plaintext"])
        else:
            _plaintext, prefix, key_hash = generate_api_key()  # 明文即弃：库里只落前缀与哈希
        row = ApiKey(
            user_id=uid, name=spec.name, key_prefix=prefix, key_hash=key_hash,
            created_at=iso(a.at), last_used_at=iso(ref["last_used"]),
        )
        session.add(row)
        session.flush()
        keys[ref["key_index"]] = row
        a.detail["key_id"] = row.id
        a.detail["key_prefix"] = prefix
    elif t == "key_revoke":
        row = keys[ref["key_index"]]
        row.revoked_at = iso(a.at)
        session.add(row)
        a.detail["key_id"] = row.id
        a.detail["key_prefix"] = row.key_prefix
    elif t == "search":
        ids = []
        for key in a.detail["doc_ids"]:
            hit = docs[key]
            ids.append(hit.id)
            if hit.owner_id != uid:  # 检索者本人的文档不计
                ledger.award(hit.owner_id, "searched", hit.id, a.at + _lag(a.seq))
        a.detail["doc_ids"] = ids

    # 事件行（与 services.events.log_event 写入的字段一致）
    row = {
        "user_id": users[a.user].id, "type": t, "doc_id": doc_id,
        "detail": json.dumps(a.detail, ensure_ascii=False), "created_at": iso(a.at),
    }
    if ghost:
        row["_ghost"] = a.doc
        ghost_events.append(row)
    else:
        events.append(row)
