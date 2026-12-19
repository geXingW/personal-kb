"""排期与事件规划：所有要写库的数据（文档 / 贡献 / 分享 / 点赞 / 项目 / 密钥 / 事件 / 积分）由同一条时间线推导。

生成顺序（后面的步骤依赖前面的可见性）：
  注册 → 文档创建时间 → 建档事件 → 项目与成员 → 贡献 / 项目分享 → API Key → 编辑 / 删除
  → 点赞 → 登录与检索（检索命中只取「当时对该检索者可见」的文档）
所有时刻都不晚于 Clock.anchor（运行时刻往前 3 分钟），任何一项放不进这个范围就跳过，绝不产生未来时间。
"""
from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time as dtime, timedelta

from .accounts import KEYS, PROJECTS, USERS, USER_BY_NAME, ProjectSpec, UserSpec
from .spec import DocSpec
from .timeutil import (
    EVENING_EARLY_WEIGHTS, EVENING_WEIGHTS, HOUR_WEIGHTS, NIGHT_HOUR_MAX, NIGHT_WEIGHTS, TZ_BJ, Clock,
    is_weekend,
)
from .topics import AFFINITY, HOT_QUERIES, LEAN_BIAS, QUERIES

EVENT_WINDOW_DAYS = 120  # 活动类事件的回填窗口（注册与更早的建档事件随实体走）
# 近 7 天只用 10 个热词：窗口按北京日历日多留 1 天，保证无论按「近 7 个日历日」还是「近 168 小时」统计，
# 查询词集合都恰好是这 10 个
HOT_WINDOW_DAYS = 8
STREAK_DAYS = 30  # 张三「今天、昨天」之外，每天至少沉淀一篇的天数
LIKE_ORDER = ("zhangsan", "lisi", "wangwu", "zhaoliu", "sunqi", "zhouba")

# 张三已贡献文档的点赞：21 篇 ×5 + 4 篇 ×4 = 121 次，集中在 25 篇上
# （只有 6 个演示账号时每篇最多被 5 人赞，「≥120 次」要求几乎所有篇目都是满分，
# 所以梯度只能体现在最后 4 篇的 4 赞上；获赞 TOP5 之间靠「被检索」次数拉开层次）
LIKES_5 = [
    "zs01", "zs02", "zs03", "zs04", "zs05", "zs06", "zs07", "zs09", "zs10", "zs11",
    "zs12", "zs13", "zs15", "zs17", "zs19", "zs20", "zs21", "zs23", "zs27", "zsw02", "zc07",
]
LIKES_4 = ["zs22", "zs24", "zs25", "zs26"]
OTHER_LIKES = {
    "lisi": {"ls01": 5, "ls02": 4, "ls03": 4, "ls04": 3, "ls07": 3},
    "wangwu": {"ww01": 4, "ww04": 3, "ww06": 3, "ww07": 2},
    "zhaoliu": {"rl01": 5, "rl02": 4, "rl03": 2},
    "sunqi": {"sq01": 5, "sq02": 4},
    "zhouba": {"zb01": 2},
}
RELIKE = [("lisi", "zs11"), ("zhaoliu", "zs20")]  # 赞 → 取消 → 再赞（最终仍算一赞）
UNLIKE_ONLY = [("wangwu", "zs28"), ("zhouba", "ls04"), ("lisi", "ww07")]  # 赞 → 取消（最终不计）

# 强制安排在凌晨的检索（用户, 天前, 时, 分）：保证「月下耕耘」对张三 / 李四 / 赵六成立
NIGHT_SEARCHES = [("zhangsan", 20, 0, 40), ("zhangsan", 9, 5, 20), ("lisi", 33, 0, 25), ("zhaoliu", 14, 2, 10)]


@dataclass
class Action:
    """时间线上的一步：对应一条 events 记录，以及写库时要做的状态变更。"""
    at: datetime
    type: str  # 事件类型（与 services.events.EVENT_TYPES 一致）
    user: str  # 发起者 username
    doc: str | None = None  # 文档 key
    detail: dict = field(default_factory=dict)  # events.detail（整数 id 由 writer 落库时回填）
    ref: dict = field(default_factory=dict)  # 写库用的内部引用，不进 events
    seq: int = 0


@dataclass
class DocPlan:
    spec: DocSpec
    created: datetime
    deleted: datetime | None = None
    contrib_at: datetime | None = None
    revoked_at: datetime | None = None
    shares: list[dict] = field(default_factory=list)  # {"pid", "at", "unshared_at"}
    updates: list[dict] = field(default_factory=list)  # {"at", "content_changed"}


@dataclass
class Plan:
    clock: Clock
    specs: dict[str, DocSpec]
    docs: dict[str, DocPlan]
    actions: list[Action]
    user_created: dict[str, datetime]

    @property
    def ghost_keys(self) -> list[str]:
        return [k for k, d in self.docs.items() if d.deleted is not None]


class Planner:
    def __init__(self, corpus: list[DocSpec], clock: Clock, rng: random.Random) -> None:
        self.clock, self.rng = clock, rng
        self.specs: dict[str, DocSpec] = {d.key: d for d in corpus}
        self.docs: dict[str, DocPlan] = {}
        self.actions: list[Action] = []
        self.user_created: dict[str, datetime] = {}
        self.project_times: dict[str, dict] = {}
        self.members: dict[str, dict[str, list]] = {}
        self.topic_pool: dict[str, list[str]] = defaultdict(list)
        for d in corpus:
            for t in d.topics:
                self.topic_pool[t].append(d.key)
        self._seq = 0

    # ---------------- 小工具 ----------------
    def _act(self, at: datetime, type_: str, user: str, doc: str | None = None,
             detail: dict | None = None, ref: dict | None = None) -> Action:
        if at > self.clock.anchor:
            at = self.clock.anchor
        self._seq += 1
        action = Action(at=at, type=type_, user=user, doc=doc, detail=detail or {}, ref=ref or {}, seq=self._seq)
        self.actions.append(action)
        return action

    def _fit(self, at: datetime, lo: datetime | None, margin_min: int = 2) -> datetime | None:
        """把时刻压进 [lo, anchor - margin]；lo 放不下返回 None（调用方跳过该动作）。"""
        hi = self.clock.anchor - timedelta(minutes=margin_min)
        if at > hi:
            at = hi
        if lo is not None and at < lo:
            return None
        return at

    def _weights(self, spec: DocSpec) -> tuple[float, ...]:
        return NIGHT_WEIGHTS if spec.night else HOUR_WEIGHTS

    # ---------------- 1. 注册 ----------------
    def _register_users(self) -> None:
        for u in USERS:
            at = self.clock.at(u.registered_days_ago, self.rng.randint(9, 11), self.rng.randint(0, 59))
            self.user_created[u.username] = at
            self._act(at, "register", u.username, detail={"username": u.username}, ref={"create": True})

    # ---------------- 2. 文档创建时间 ----------------
    def _today_unusable(self) -> bool:
        """今天已过去的时间是否全在凌晨（对不允许凌晨事件的用户来说等于「今天还没开始」）。"""
        return self.clock.anchor < self.clock.day_start(0) + timedelta(hours=NIGHT_HOUR_MAX)

    def _today_time(self, spec: DocSpec, latest: datetime | None = None) -> datetime:
        u = USER_BY_NAME[spec.owner]
        night_ok = u.night_ok or spec.night
        fallback = EVENING_EARLY_WEIGHTS if latest is not None else EVENING_WEIGHTS
        if not night_ok and self._today_unusable():
            # 今天还没过早上 6 点、且该用户不允许凌晨事件：这一天的沉淀整体后移到昨晚
            return self.clock.sample_time(1, self.rng, night_ok=True, weights=fallback)
        return self.clock.sample_today(
            self.rng, night_ok=night_ok, weights=self._weights(spec), latest=latest, fallback_weights=fallback
        )

    def _schedule_docs(self) -> None:
        groups: dict[tuple[str, str], list[DocSpec]] = defaultdict(list)
        for spec in self.specs.values():  # 保持语料顺序
            groups[(spec.owner, spec.slot.split(":", 1)[0])].append(spec)

        created_at: dict[str, datetime] = {}
        # 今天建档、之后还有贡献 / 点赞的文档：最晚建在 2 小时前，给后续动作留出时间；
        # 今天还不满 2 小时（凌晨刚跑）→ latest 取今天零点，sample_today 会把它退回昨晚早些时候
        latest_today = self.clock.now - timedelta(hours=2)
        if latest_today.date() != self.clock.today:
            latest_today = self.clock.day_start(0)

        for spec in self.specs.values():
            kind, _, arg = spec.slot.partition(":")
            u = USER_BY_NAME[spec.owner]
            dt: datetime | None = None
            if kind == "today":
                dt = self._today_time(spec, latest_today if spec.share_tokens() else None)
            elif kind == "yesterday":
                dt = self.clock.sample_time(1, self.rng, night_ok=u.night_ok or spec.night, weights=self._weights(spec))
            elif kind == "day":
                dt = self.clock.sample_time(int(arg), self.rng, night_ok=u.night_ok or spec.night, weights=self._weights(spec))
            else:
                lo, hi = {"old": (95, 150), "mid": (36, 94), "recent": (2, 34)}.get(kind, (None, None))  # type: ignore[assignment]
                if lo is not None:
                    n = min(self.rng.randint(lo, hi), u.registered_days_ago - 2)  # 不早于注册
                    dt = self.clock.sample_time(n, self.rng, night_ok=u.night_ok or spec.night, weights=self._weights(spec))
            if dt is not None:
                created_at[spec.key] = dt

        # 按周排期的周报（周一上午）与会议纪要（周三会后）
        for (owner, kind), lst in groups.items():
            u = USER_BY_NAME[owner]
            if kind == "weekly":
                base = self.clock.latest_past_weekday(0, 9)
                for i, s in enumerate(lst):
                    dt = base - timedelta(days=7 * i) + timedelta(minutes=self.rng.randint(5, 95), seconds=self.rng.randint(0, 59))
                    created_at[s.key] = self.clock.clamp_past(dt)
            elif kind == "minutes":
                base = self.clock.latest_past_weekday(2, 16)
                for i, s in enumerate(lst):
                    dt = base - timedelta(days=7 * i) + timedelta(minutes=self.rng.randint(45, 110), seconds=self.rng.randint(0, 59))
                    created_at[s.key] = self.clock.clamp_past(dt)
            elif kind == "run7":  # 连续 7 天：列表顺序依次落到起始日起的 7 天
                start = u.run7 or 0
                for i, s in enumerate(lst):
                    created_at[s.key] = self.clock.sample_time(
                        start + i, self.rng, night_ok=u.night_ok or s.night, weights=self._weights(s)
                    )

        # 张三的连续沉淀：今天、昨天之外的 STREAK_DAYS 天，每天至少一篇
        zs = "zhangsan"
        dated: dict[int, int] = defaultdict(int)
        for key, dt in created_at.items():
            if self.specs[key].owner == zs:
                dated[(self.clock.today - dt.date()).days] += 1
        pool = sorted(groups.get((zs, "streak"), []), key=lambda s: s.source != "agent")  # 对话精华落在更近的日期
        it = iter(pool)
        for day in range(2, 2 + STREAK_DAYS):
            if dated.get(day, 0) == 0:
                try:
                    s = next(it)
                except StopIteration as e:  # pragma: no cover —— 语料不足才会发生
                    raise AssertionError("张三的连续沉淀文档不够，无法保证每天一篇") from e
                created_at[s.key] = self.clock.sample_time(day, self.rng, night_ok=True, weights=self._weights(s))
                dated[day] += 1
        single = [d for d in range(2, 2 + STREAK_DAYS) if dated.get(d, 0) == 1]
        for s in it:  # 多出来的文档：作为第二篇落到当天只有一篇的日子
            day = self.rng.choice(single)
            created_at[s.key] = self.clock.sample_time(day, self.rng, night_ok=True, weights=self._weights(s))
            dated[day] += 1

        # 同一人同一天的多篇：按时间排序并保证间隔 ≥ 3 分钟，且都不晚于 anchor
        by_day: dict[tuple[str, object], list[list]] = defaultdict(list)
        for key, dt in created_at.items():
            by_day[(self.specs[key].owner, dt.date())].append([dt, key])
        for items in by_day.values():
            items.sort()
            nxt: datetime | None = None
            for i in range(len(items) - 1, -1, -1):
                t = items[i][0]
                limit = self.clock.anchor if nxt is None else nxt - timedelta(minutes=3)
                if t > limit:
                    t = limit
                day_start = datetime.combine(items[i][0].date(), dtime.min, TZ_BJ)
                if t < day_start:
                    t = day_start + timedelta(minutes=1)
                items[i][0] = t
                nxt = t
            for dt, key in items:
                created_at[key] = dt

        for key, dt in created_at.items():
            spec = self.specs[key]
            if spec.builder:
                spec.builder(dt)  # 模板文档：按创建日期回填标题与正文
            self.docs[key] = DocPlan(spec=spec, created=dt)

    # ---------------- 3. 建档事件 ----------------
    def _doc_events(self) -> None:
        for key, dp in self.docs.items():
            spec = dp.spec
            at = dp.created + timedelta(seconds=self.rng.randint(1, 4))
            if spec.source == "upload":
                self._act(at, "upload", spec.owner, key,
                          detail={"title": spec.title, "source": "upload", "filename": spec.filename},
                          ref={"create": True})
            else:
                self._act(at, "doc_create", spec.owner, key,
                          detail={"title": spec.title, "source": spec.source}, ref={"create": True})

    # ---------------- 4. 项目与成员 ----------------
    def _projects(self) -> None:
        for p in sorted(PROJECTS, key=lambda x: -x.created_day):  # 最早创建的先处理
            created = self.clock.at(p.created_day, self.rng.randint(10, 17), self.rng.randint(0, 59))
            self.project_times[p.pid] = {"created": created, "dissolved": None, "spec": p}
            self.members[p.pid] = {p.owner: [created, None]}
            self._act(created, "project_create", p.owner, detail={"name": p.name}, ref={"pid": p.pid})
            last = created
            for day, names in sorted(p.joins, key=lambda x: -x[0]):
                at = max(self.clock.at(day, self.rng.randint(9, 18), self.rng.randint(0, 59)), last + timedelta(minutes=5))
                for n in names:
                    self.members[p.pid][n] = [at, None]
                self._act(at, "member_add", p.owner, detail={"project_id": None, "usernames": list(names)}, ref={"pid": p.pid})
                last = at
            for day, name, via in sorted(p.leaves, key=lambda x: -x[0]):
                at = max(self.clock.at(day, self.rng.randint(9, 18), self.rng.randint(0, 59)), last + timedelta(minutes=5))
                self.members[p.pid][name][1] = at
                self._act(at, "member_remove", p.owner if via == "remove" else name,
                          detail={"project_id": None, "user_id": None, "via": via}, ref={"pid": p.pid, "member": name})
                last = at
            if p.dissolved_day is not None:
                at = max(self.clock.at(p.dissolved_day, self.rng.randint(10, 18), self.rng.randint(0, 59)),
                         last + timedelta(hours=1))
                self.project_times[p.pid]["dissolved"] = at
                self._act(at, "project_dissolve", p.owner, detail={"name": p.name}, ref={"pid": p.pid})

    def _joined_at(self, pid: str, user: str) -> datetime:
        return self.members[pid][user][0]

    # ---------------- 5. 贡献与项目分享 ----------------
    def _contrib_time(self, created: datetime) -> datetime | None:
        age = (self.clock.anchor - created).total_seconds() / 86400
        if created.date() == self.clock.today:
            delay = self.rng.uniform(15, 75) * 60
        elif age <= 8:
            delay = self.rng.uniform(20 / 60, 12) * 3600
        elif age <= 40:
            delay = self.rng.uniform(2, 72) * 3600
        else:
            delay = self.rng.uniform(2, 120) * 3600
        return self._fit(created + timedelta(seconds=delay), created + timedelta(minutes=2), 5)

    def _share_time(self, key: str, pid: str, not_before: datetime | None) -> datetime | None:
        p = self.project_times[pid]
        base = max(self.docs[key].created, p["created"], self._joined_at(pid, self.docs[key].spec.owner))
        base = base + timedelta(minutes=10)
        if not_before is not None:
            base = max(base, not_before + timedelta(minutes=10))
        at = base + timedelta(hours=self.rng.uniform(1, 96))
        if p["dissolved"] is not None:
            at = min(at, p["dissolved"] - timedelta(minutes=30))
        return self._fit(at, base, 5)

    def _contrib_and_shares(self) -> None:
        for key, dp in self.docs.items():
            spec = dp.spec
            if dp.deleted is not None or not spec.share:
                continue
            last: datetime | None = None
            for tok in spec.share_tokens():
                if tok == "contrib":
                    at = self._contrib_time(dp.created)
                    if at is None:
                        continue
                    dp.contrib_at = at
                    self._act(at, "contribute", spec.owner, key, detail={"title": spec.title}, ref={"contribute": True})
                    last = at
                elif tok == "revoke":
                    base = dp.contrib_at or dp.created
                    at = self._fit(base + timedelta(hours=self.rng.uniform(24, 72)), base + timedelta(minutes=10), 30)
                    if at is None:
                        continue
                    dp.revoked_at = at
                    self._act(at, "revoke", spec.owner, key, detail={"title": spec.title}, ref={"revoke": True})
                    last = at
                else:
                    unshare = tok.endswith("!")
                    pid = tok.rstrip("!")
                    at = self._share_time(key, pid, last)
                    if at is None:
                        continue
                    self._act(at, "doc_share", spec.owner, key,
                              detail={"project_id": None, "title": spec.title}, ref={"pid": pid})
                    last = at
                    rec = {"pid": pid, "at": at, "unshared_at": None}
                    dp.shares.append(rec)
                    if unshare:
                        off = self._fit(at + timedelta(hours=self.rng.uniform(12, 120)), at + timedelta(minutes=30), 30)
                        if off is not None:
                            rec["unshared_at"] = off
                            self._act(off, "doc_unshare", spec.owner, key,
                                      detail={"project_id": None, "title": spec.title}, ref={"pid": pid})
                            last = off

    # ---------------- 6. API Key ----------------
    def _keys(self) -> None:
        for i, k in enumerate(KEYS):
            created = self.clock.at(k.created_day, self.rng.randint(9, 18), self.rng.randint(0, 59))
            if k.last_used_day == 0:
                last_used = self.clock.sample_today(self.rng, night_ok=True)
            else:
                last_used = self.clock.at(k.last_used_day, self.rng.randint(8, 21), self.rng.randint(0, 59))
            last_used = max(last_used, created + timedelta(minutes=5))
            self._act(created, "key_create", k.username, detail={"key_id": None, "name": k.name, "key_prefix": ""},
                      ref={"key_index": i, "last_used": last_used, "plaintext": k.plaintext})
            if k.revoked_day is not None:
                at = self.clock.at(k.revoked_day, min(22, last_used.hour + 1), self.rng.randint(0, 59))
                at = max(at, last_used + timedelta(hours=1))
                self._act(at, "key_revoke", k.username, detail={"key_id": None, "key_prefix": ""},
                          ref={"key_index": i, "revoke": True})

    # ---------------- 7. 编辑与删除 ----------------
    def _updates_and_deletes(self) -> None:
        for key, dp in self.docs.items():
            spec = dp.spec
            if spec.ghost_days is not None:  # 幽灵文档：只留创建与删除事件，不留文档与积分
                at = self._fit(dp.created + timedelta(days=spec.ghost_days, minutes=self.rng.randint(20, 360)),
                               dp.created + timedelta(minutes=5), 5)
                if at is not None:
                    dp.deleted = at
                    self._act(at, "doc_delete", spec.owner, key,
                              detail={"title": spec.title, "was_contributed": False}, ref={"delete": True})
                continue
            at, n = dp.created, spec.edits + (1 if spec.tag_edit else 0)
            for i in range(n):
                if dp.created.date() == self.clock.today:
                    delay = self.rng.uniform(10, 50) * 60
                elif i == 0:
                    delay = self.rng.uniform(0.5, 72) * 3600
                else:
                    delay = self.rng.uniform(24, 240) * 3600
                nxt = self._fit(at + timedelta(seconds=delay), at + timedelta(minutes=5), 3)
                if nxt is None:
                    break
                content_changed = not (spec.tag_edit and i == 0)
                dp.updates.append({"at": nxt, "content_changed": content_changed})
                self._act(nxt, "doc_update", spec.owner, key,
                          detail={"title": spec.title, "content_changed": content_changed})
                at = nxt

    # ---------------- 8. 点赞 ----------------
    def _like_time(self, start: datetime, spread_days: float) -> datetime | None:
        span = min(spread_days, (self.clock.anchor - start).total_seconds() / 86400)
        if span <= 0:
            return None
        return self._fit(start + timedelta(days=(self.rng.random() ** 1.3) * span), start, 10)

    def _like(self, user: str, key: str, at: datetime) -> None:
        self._act(at, "like", user, key, detail={"title": self.specs[key].title})

    def _unlike(self, user: str, key: str, at: datetime) -> None:
        self._act(at, "unlike", user, key, detail={"title": self.specs[key].title})

    def _likes(self) -> None:
        plan: list[tuple[str, int, int]] = []  # (doc key, 点赞数, 轮转起点)
        for i, key in enumerate(LIKES_5):
            plan.append((key, 5, i))
        for i, key in enumerate(LIKES_4):
            plan.append((key, 4, i + 2))
        for owner, table in OTHER_LIKES.items():
            for i, (key, n) in enumerate(table.items()):
                plan.append((key, n, i + 1))

        special = set(RELIKE) | set(UNLIKE_ONLY)
        for key, n, offset in plan:
            owner = self.specs[key].owner
            others = [u for u in LIKE_ORDER if u != owner]
            excluded = {u for u, k in UNLIKE_ONLY if k == key}
            for shift in range(len(others)):
                rotated = others[shift:] + others[:shift]
                if not (set(rotated[:n]) & excluded):
                    break
            likers = rotated[offset % len(others):] + rotated[:offset % len(others)]
            for user in likers[:n]:
                if (user, key) in special:  # 这一对的赞由下面的「赞 → 取消 → 再赞」单独产生
                    continue
                start = (self.docs[key].contrib_at or self.docs[key].created) + timedelta(minutes=15)
                if self.docs[key].created.date() == self.clock.today:
                    at = self._fit(start + timedelta(minutes=self.rng.randint(5, 40)), start, 3)
                else:
                    at = self._like_time(start, 40)
                if at is not None:
                    self._like(user, key, at)

        for user, key in RELIKE:  # 赞 → 取消 → 再赞
            start = self.docs[key].contrib_at or self.docs[key].created
            t1 = self._like_time(start + timedelta(days=1), 20)
            if t1 is None:
                continue
            self._like(user, key, t1)
            t2 = self._fit(t1 + timedelta(hours=self.rng.uniform(6, 72)), t1 + timedelta(minutes=30), 1440)
            if t2 is None:
                continue
            self._unlike(user, key, t2)
            t3 = self._fit(t2 + timedelta(hours=self.rng.uniform(24, 96)), t2 + timedelta(minutes=30), 10)
            if t3 is not None:
                self._like(user, key, t3)

        for user, key in UNLIKE_ONLY:  # 赞 → 取消
            start = self.docs[key].contrib_at or self.docs[key].created
            t1 = self._like_time(start + timedelta(days=1), 25)
            if t1 is None:
                continue
            self._like(user, key, t1)
            t2 = self._fit(t1 + timedelta(hours=self.rng.uniform(6, 120)), t1 + timedelta(minutes=30), 10)
            if t2 is not None:
                self._unlike(user, key, t2)

    # ---------------- 9. 可见性与检索命中 ----------------
    def _alive(self, key: str, t: datetime) -> bool:
        dp = self.docs[key]
        return dp.created <= t and (dp.deleted is None or t < dp.deleted)

    def _visible(self, user: str, key: str, t: datetime) -> bool:
        if self.specs[key].owner == user:
            return self._alive(key, t)
        dp = self.docs[key]
        if dp.contrib_at is not None and dp.contrib_at <= t and (dp.revoked_at is None or t < dp.revoked_at):
            return True
        for s in dp.shares:
            if not (s["at"] <= t and (s["unshared_at"] is None or t < s["unshared_at"])):
                continue
            p = self.project_times[s["pid"]]
            if not (p["created"] <= t and (p["dissolved"] is None or t < p["dissolved"])):
                continue
            m = self.members[s["pid"]].get(user)
            if m and m[0] <= t and (m[1] is None or t < m[1]):
                return True
        return False

    def _hits(self, q, user: str, t: datetime, scope: str) -> list[str]:
        rng = self.rng
        keys = list(q.docs) + [k for k in self.topic_pool.get(q.topic, []) if k not in q.docs]
        own, shared, proj = [], [], []
        for k in keys:
            if not self._alive(k, t):
                continue
            if self.specs[k].owner == user:
                own.append(k)
            else:
                dp = self.docs[k]
                if dp.contrib_at is not None and dp.contrib_at <= t and (dp.revoked_at is None or t < dp.revoked_at):
                    shared.append(k)
                elif self._visible(user, k, t):
                    proj.append(k)
        if scope == "private":
            n = min(len(own), rng.randint(1, 6))
            return own[:n]
        others = shared if scope == "shared" else shared + proj
        if scope == "shared":
            own = []
        if not others and not own:
            return []
        k = rng.choices((1, 2, 3, 4, 5, 6), weights=(10, 22, 28, 20, 12, 8), k=1)[0]
        picked = others[:k]
        rest = others[k:]
        if rest:
            m = rng.choices((0, 1, 2, 3), weights=(40, 30, 20, 10), k=1)[0]
            picked += rng.sample(rest, min(len(rest), m))
        n_own = min(len(own), rng.randint(1, 3)) if own else 0
        ids = picked + own[:n_own]
        rng.shuffle(ids)
        return ids

    def _scope(self) -> str:
        return self.rng.choices(("all", "shared", "private"), weights=(80, 12, 8), k=1)[0]

    def _pick_query(self, user: str):
        topics, weights = zip(*AFFINITY[user].items())
        topic = self.rng.choices(topics, weights=weights, k=1)[0]
        cands = [q for q in QUERIES if q.topic == topic]
        bias = LEAN_BIAS.get(user, {})
        w = [q.weight * bias.get(q.lean, 1.0) for q in cands]
        return self.rng.choices(cands, weights=w, k=1)[0]

    @staticmethod
    def _hot_counts(total: int) -> list[int]:
        """近 7 天热词次数：按权重分配且严格递减（保证梯度）。"""
        w = [q.hot_weight for q in HOT_QUERIES]
        s = float(sum(w))
        raw = [total * x / s for x in w]
        counts = [int(x) for x in raw]
        for i in sorted(range(len(w)), key=lambda i: raw[i] - counts[i], reverse=True)[: total - sum(counts)]:
            counts[i] += 1
        for i in range(1, len(counts)):
            counts[i] = min(counts[i], counts[i - 1] - 1)
        counts[-1] = max(1, counts[-1])
        counts[0] += total - sum(counts)
        return counts

    def _search(self, user: str, q, at: datetime) -> None:
        scope = self._scope()
        ids = self._hits(q, user, at, scope)
        self._act(at, "search", user, detail={
            "query": q.text, "scope": scope, "mode": "hybrid", "hits": len(ids),
            "took_ms": self.rng.randint(18, 160), "doc_ids": ids,
        })

    # ---------------- 10. 登录与检索 ----------------
    def _logins_and_searches(self) -> None:
        week_slots: list[tuple[datetime, str]] = []  # 近 7 个日历日的检索时隙（统一分配热词）
        margin_slots: list[tuple[datetime, str]] = []  # 再往前 1 个日历日的检索时隙（同样只用热词，见 HOT_WINDOW_DAYS）
        for day in range(0, EVENT_WINDOW_DAYS):
            weekend = is_weekend(self.clock.today - timedelta(days=day))
            for u in USERS:
                # 登录
                if day == 0:
                    logins = 1
                else:
                    p = 0.35 if weekend else 0.8
                    logins = (1 if self.rng.random() < p else 0) + (1 if self.rng.random() < 0.12 else 0)
                for _ in range(logins):
                    at = self._today_time_for(u.username) if day == 0 else self.clock.sample_time(day, self.rng, night_ok=u.night_ok)
                    self._act(at, "login", u.username, detail={"username": u.username, "via": u.login_via})
                # 检索
                if day == 0:
                    n = u.today_searches
                else:
                    base = u.weekday_searches * (0.4 if weekend else 1.0)
                    n = int(round(base * self.rng.uniform(0.75, 1.25)))
                times = []
                for _ in range(n):
                    at = self._today_time_for(u.username) if day == 0 else self.clock.sample_time(day, self.rng, night_ok=u.night_ok)
                    times.append(at)
                for at in times:
                    if day < HOT_WINDOW_DAYS - 1:
                        week_slots.append((at, u.username))
                    elif day < HOT_WINDOW_DAYS:
                        margin_slots.append((at, u.username))
                    else:
                        self._search(u.username, self._pick_query(u.username), at)
        # 凌晨的强制检索
        for user, day, hour, minute in NIGHT_SEARCHES:
            at = self.clock.at(day, hour, minute, self.rng.randint(0, 59))
            self._search(user, self._pick_query(user), at)
        # 近 7 天：只用 10 个热词，次数有梯度（近 7 个日历日、再往前 1 天各分配一次，两边都严格递减）
        for slots in (week_slots, margin_slots):
            slots.sort()
            alloc: list[object] = []
            for q, c in zip(HOT_QUERIES, self._hot_counts(len(slots))):
                alloc.extend([q] * c)
            self.rng.shuffle(alloc)
            for (at, user), q in zip(slots, alloc):
                self._search(user, q, at)

    def _today_time_for(self, user: str) -> datetime:
        u = USER_BY_NAME[user]
        if not u.night_ok and self._today_unusable():
            return self.clock.sample_time(1, self.rng, night_ok=True, weights=EVENING_WEIGHTS)
        return self.clock.sample_today(self.rng, night_ok=u.night_ok)

    # ---------------- 入口 ----------------
    def build(self) -> Plan:
        self._register_users()
        self._schedule_docs()
        self._doc_events()
        self._projects()
        self._contrib_and_shares()
        self._keys()
        self._updates_and_deletes()
        self._likes()
        self._logins_and_searches()
        self.actions.sort(key=lambda a: (a.at, a.seq))
        self._validate()
        return Plan(self.clock, self.specs, self.docs, self.actions, self.user_created)

    def _validate(self) -> None:
        known = set(self.specs)
        for q in QUERIES:
            missing = [k for k in q.docs if k not in known]
            assert not missing, f"检索词「{q.text}」引用了不存在的文档: {missing}"
        like_keys = LIKES_5 + LIKES_4 + [k for t in OTHER_LIKES.values() for k in t]
        like_keys += [k for _u, k in RELIKE + UNLIKE_ONLY]
        missing = sorted({k for k in like_keys if k not in known})
        assert not missing, f"点赞表引用了不存在的文档: {missing}"
        anchor = self.clock.anchor
        for a in self.actions:
            assert a.at <= anchor, f"事件落在未来: {a.type} {a.at}"
        for key, dp in self.docs.items():
            assert dp.created <= anchor, f"文档创建时间落在未来: {key}"
            assert dp.spec.title and dp.spec.content, f"文档缺少标题或正文: {key}"
