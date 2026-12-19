"""成长体系领域服务：知识分流水（point_ledger）、等级、勋章（REST 与 MCP 双通道复用）。

设计口径（对照设计原型的成长体系屏）：
- 知识分只增不减：一切加分落 point_ledger 流水（不走 events 埋点，
  EVENT_TYPES 白名单不变），总积分 = SUM(points)；撤回贡献 / 取消点赞
  不扣分（演示语义）；
- 日上限按北京当日（stats.bj_today 口径）同 rule 流水计数判断，
  达限静默跳过（award_points 返回 None），与调用方同 Session 同事务；
- 等级 7 级（农场生长隐喻），按累计知识分自动晋级；
- 勋章 17 枚逐枚实时判定（条件全部可从现有表派生：文档 / 贡献 / 点赞 /
  检索流水 / 项目 / 密钥 / 连续活跃等），解锁时间戳落 medal_unlocks
  （唯一约束保证幂等），隐藏彩蛋类未解锁时名称与条件由序列化层掩码；
- 每篇命中文档的被检索次数 = COUNT(point_ledger WHERE rule='searched'
  AND doc_id=X)，贡献榜 / 热门文档统计据此派生。
"""
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from server.services.stats import TZ_BEIJING, bj_today
from server.db.models import MedalUnlock, PointLedger

# ---------- 知识分规则（rule key -> 分值 / 日上限 / 文案；顺序即成长页规则表顺序） ----------

RULES: dict[str, dict] = {
    "contribute": {"action": "贡献文档到共享库", "points": 10, "daily_cap": None},
    "upload": {"action": "文件上传建档", "points": 8, "daily_cap": None},
    "manual_create": {"action": "手动录入文档", "points": 5, "daily_cap": None},
    "agent_create": {"action": "Agent 存档", "points": 3, "daily_cap": 20},
    "share": {"action": "分享文档到项目", "points": 5, "daily_cap": 50},
    "liked": {"action": "文档被点赞", "points": 2, "daily_cap": None},
    "searched": {"action": "文档被检索", "points": 1, "daily_cap": None},
}

# ---------- 等级（L1~L7 农场生长隐喻；min_points 为晋级门槛） ----------

LEVELS: list[tuple[int, str, int]] = [
    (1, "种子", 0),
    (2, "幼苗", 100),
    (3, "新芽", 500),
    (4, "成株", 1500),
    (5, "开花", 4000),
    (6, "结果", 9000),
    (7, "丰收", 20000),
]

HIDDEN_CATEGORY = "隐藏彩蛋"
HIDDEN_MASK = "？？？"

OLD_DOC_DAYS = 90  # 隐藏彩蛋「旧识重逢」的沉睡判定天数
NIGHT_HOUR_MAX = 6  # 隐藏彩蛋「月下耕耘」的凌晨上界（北京 0~6 点，不含 6）


def _level_entry(no: int, name: str, min_points: int) -> dict:
    return {"no": no, "name": name, "min_points": min_points}


def level_of(points: int) -> tuple[dict, dict | None]:
    """累计知识分 -> (当前等级, 下一等级或 None)。L7 时 next 为 None。"""
    idx = 0
    for i, (_, _, min_points) in enumerate(LEVELS):
        if points >= min_points:
            idx = i
    cur = _level_entry(*LEVELS[idx])
    nxt = _level_entry(*LEVELS[idx + 1]) if idx + 1 < len(LEVELS) else None
    return cur, nxt


def rules_out() -> list[dict]:
    """成长页规则表序列化（daily_cap 无上限为 None）。"""
    return [
        {"rule": rule, "action": spec["action"], "points": spec["points"], "daily_cap": spec["daily_cap"]}
        for rule, spec in RULES.items()
    ]


# ---------- 加分入口（与业务写操作同 Session 同事务；达日上限静默跳过） ----------

def award_points(
    session: Session, user_id: int, rule: str, doc_id: int | None = None
) -> PointLedger | None:
    """记一条知识分流水；日上限按北京当日同 rule 流水计数判断，达限返回 None。

    同事务内先插入未提交的行对后续计数可见（Session autoflush），连续
    调用的上限判断不受影响。
    """
    if rule not in RULES:
        raise ValueError(f"未登记的知识分规则: {rule}")
    spec = RULES[rule]
    if spec["daily_cap"] is not None:
        used = session.execute(
            text(
                "SELECT COUNT(*) FROM point_ledger WHERE user_id = :uid AND rule = :r "
                "AND date(created_at, '+8 hours') = :d"
            ),
            {"uid": user_id, "r": rule, "d": bj_today().strftime("%Y-%m-%d")},
        ).scalar_one()
        if used >= spec["daily_cap"]:
            return None
    entry = PointLedger(user_id=user_id, rule=rule, points=spec["points"], doc_id=doc_id)
    session.add(entry)
    session.flush()
    return entry


def total_points(session: Session, user_id: int) -> int:
    """累计知识分 = SUM(point_ledger.points)（无流水为 0）。"""
    return int(
        session.execute(
            text("SELECT COALESCE(SUM(points), 0) FROM point_ledger WHERE user_id = :uid"),
            {"uid": user_id},
        ).scalar_one()
    )


# ---------- 勋章判定统计（一次预取，17 枚勋章共用） ----------

def _longest_streak(days: set[str]) -> int:
    """日期集合（YYYY-MM-DD）的最长连续段长度。"""
    best = 0
    for d in days:
        start = date.fromisoformat(d)
        if (start - timedelta(days=1)).isoformat() in days:
            continue  # 非连续段起点，跳过
        length, cur = 0, start
        while cur.isoformat() in days:
            length += 1
            cur += timedelta(days=1)
        best = max(best, length)
    return best


def medal_stats(session: Session, uid: int) -> dict:
    """勋章判定所需的全部统计量（文档 / 贡献 / 被赞 / 被检索 / 项目 / 密钥 / 活跃）。"""
    settle_days = {
        row[0]
        for row in session.execute(
            text(
                "SELECT DISTINCT date(created_at, '+8 hours') FROM events "
                "WHERE user_id = :uid AND type IN ('doc_create', 'upload')"
            ),
            {"uid": uid},
        ).all()
    }
    cutoff = datetime.now(TZ_BEIJING) - timedelta(days=OLD_DOC_DAYS)
    return {
        "doc_count": session.execute(
            text("SELECT COUNT(*) FROM documents WHERE owner_id = :uid"), {"uid": uid}
        ).scalar_one(),
        "contribution_count": session.execute(
            text("SELECT COUNT(*) FROM contributions WHERE owner_id = :uid"), {"uid": uid}
        ).scalar_one(),
        # 其文档被赞总数（自赞也在 doc_likes 里，计数口径与"累计获赞"一致）
        "likes_received": session.execute(
            text(
                "SELECT COUNT(*) FROM doc_likes dl JOIN documents d ON d.id = dl.doc_id "
                "WHERE d.owner_id = :uid"
            ),
            {"uid": uid},
        ).scalar_one(),
        # 单篇文档被检索次数的最大值（searched 流水按 doc_id 聚合）
        "max_doc_searched": session.execute(
            text(
                "SELECT MAX(c) FROM (SELECT COUNT(*) AS c FROM point_ledger "
                "WHERE user_id = :uid AND rule = 'searched' GROUP BY doc_id)"
            ),
            {"uid": uid},
        ).scalar_one()
        or 0,
        # 其文档被分享到的不同项目数
        "shared_project_count": session.execute(
            text(
                "SELECT COUNT(DISTINCT ds.project_id) FROM doc_shares ds "
                "JOIN documents d ON d.id = ds.doc_id WHERE d.owner_id = :uid"
            ),
            {"uid": uid},
        ).scalar_one(),
        "project_created": session.execute(
            text("SELECT COUNT(*) FROM projects WHERE owner_id = :uid"), {"uid": uid}
        ).scalar_one(),
        "project_joined": session.execute(
            text("SELECT COUNT(*) FROM project_members WHERE user_id = :uid"), {"uid": uid}
        ).scalar_one(),
        "api_key_count": session.execute(
            text("SELECT COUNT(*) FROM api_keys WHERE user_id = :uid"), {"uid": uid}
        ).scalar_one(),
        "agent_doc_count": session.execute(
            text("SELECT COUNT(*) FROM documents WHERE owner_id = :uid AND source = 'agent'"),
            {"uid": uid},
        ).scalar_one(),
        "settle_streak": _longest_streak(settle_days),
        # 凌晨（北京 0~6 点）有过沉淀或检索行为
        "night_activity": session.execute(
            text(
                "SELECT 1 FROM events WHERE user_id = :uid "
                "AND type IN ('doc_create', 'upload', 'search') "
                "AND CAST(strftime('%H', created_at, '+8 hours') AS INTEGER) < :h LIMIT 1"
            ),
            {"uid": uid, "h": NIGHT_HOUR_MAX},
        ).first()
        is not None,
        # 沉睡 OLD_DOC_DAYS 天以上的旧文档被检索唤醒（searched 流水关联文档创建时间）
        "old_doc_searched": session.execute(
            text(
                "SELECT 1 FROM point_ledger pl JOIN documents d ON d.id = pl.doc_id "
                "WHERE pl.user_id = :uid AND pl.rule = 'searched' "
                "AND d.created_at <= :cutoff LIMIT 1"
            ),
            {"uid": uid, "cutoff": cutoff.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"},
        ).first()
        is not None,
    }


# ---------- 勋章定义（17 枚：名称 / 条件对照原型成长体系屏；check 基于 medal_stats） ----------

MEDALS: list[dict] = [
    # 沉淀类
    {"key": "first_doc", "name": "破土而出", "rarity": "bronze", "category": "沉淀",
     "condition": "创建第 1 篇文档", "check": lambda s: s["doc_count"] >= 1},
    {"key": "prolific_writer", "name": "笔耕不辍", "rarity": "silver", "category": "沉淀",
     "condition": "累计沉淀 50 篇文档", "check": lambda s: s["doc_count"] >= 50},
    {"key": "great_works", "name": "著作等身", "rarity": "gold", "category": "沉淀",
     "condition": "累计沉淀 200 篇文档", "check": lambda s: s["doc_count"] >= 200},
    # 共享类
    {"key": "first_contribute", "name": "慷慨分享", "rarity": "bronze", "category": "共享",
     "condition": "首次贡献到团队共享库", "check": lambda s: s["contribution_count"] >= 1},
    {"key": "knowledge_gardener", "name": "知识园丁", "rarity": "silver", "category": "共享",
     "condition": "累计贡献 30 篇文档", "check": lambda s: s["contribution_count"] >= 30},
    {"key": "universal_light", "name": "普惠之光", "rarity": "gold", "category": "共享",
     "condition": "文档被 3 个以上项目引用分享", "check": lambda s: s["shared_project_count"] >= 3},
    # 影响力类
    {"key": "first_liked", "name": "初获认可", "rarity": "bronze", "category": "影响力",
     "condition": "文档首次被点赞", "check": lambda s: s["likes_received"] >= 1},
    {"key": "popularity_star", "name": "人气之星", "rarity": "silver", "category": "影响力",
     "condition": "累计获赞 100 次", "check": lambda s: s["likes_received"] >= 100},
    {"key": "hot_doc", "name": "热门文档", "rarity": "gold", "category": "影响力",
     "condition": "单篇文档被检索 100 次", "check": lambda s: s["max_doc_searched"] >= 100},
    # 协作与极客类
    {"key": "project_founder", "name": "项目发起人", "rarity": "bronze", "category": "协作与极客",
     "condition": "创建第一个项目", "check": lambda s: s["project_created"] >= 1},
    {"key": "team_glue", "name": "团队粘合剂", "rarity": "silver", "category": "协作与极客",
     "condition": "参与 5 个项目", "check": lambda s: s["project_joined"] >= 5},
    {"key": "mcp_pioneer", "name": "AI 直连者", "rarity": "purple", "category": "协作与极客",
     "condition": "首次接入 MCP，让 Agent 拥有团队记忆", "check": lambda s: s["api_key_count"] >= 1},
    {"key": "human_ai", "name": "人机共智", "rarity": "gold", "category": "协作与极客",
     "condition": "Agent 写入 100 篇对话精华", "check": lambda s: s["agent_doc_count"] >= 100},
    # 勤奋类
    {"key": "week_streak", "name": "七日一觉", "rarity": "bronze", "category": "勤奋",
     "condition": "连续 7 天有沉淀行为", "check": lambda s: s["settle_streak"] >= 7},
    {"key": "month_streak", "name": "坚持不懈", "rarity": "silver", "category": "勤奋",
     "condition": "连续 30 天有沉淀行为", "check": lambda s: s["settle_streak"] >= 30},
    # 隐藏彩蛋（解锁前名称与条件由序列化层掩码）
    {"key": "night_owl", "name": "月下耕耘", "rarity": "purple", "category": HIDDEN_CATEGORY,
     "condition": "在北京时间凌晨 0~6 点留下过沉淀或检索行为",
     "check": lambda s: s["night_activity"]},
    {"key": "old_friend", "name": "旧识重逢", "rarity": "gold", "category": HIDDEN_CATEGORY,
     "condition": "一篇沉睡 90 天以上的旧文档被检索唤醒",
     "check": lambda s: s["old_doc_searched"]},
]

_MEDAL_BY_KEY = {m["key"]: m for m in MEDALS}


def _medal_item(medal: dict, unlocked: bool, unlocked_at: str | None) -> dict:
    """勋章条目序列化；隐藏彩蛋未解锁时名称与条件掩码为 ？？？。"""
    item = {
        "key": medal["key"],
        "name": medal["name"],
        "rarity": medal["rarity"],
        "category": medal["category"],
        "condition": medal["condition"],
        "unlocked": unlocked,
        "unlocked_at": unlocked_at,
    }
    if not unlocked and medal["category"] == HIDDEN_CATEGORY:
        item["name"] = HIDDEN_MASK
        item["condition"] = HIDDEN_MASK
    return item


# ---------- 成长总览（GET /api/growth/me 的响应组装；勋章解锁落库写读路径） ----------

def growth_overview(session: Session, uid: int) -> dict:
    """总积分 / 等级 / 勋章墙 / 最近勋章 / 规则表的完整响应体。

    勋章解锁实时判定后对比 medal_unlocks 已落库集合，新解锁的补落库
    （唯一约束幂等），使 unlocked_at 有真实时间戳、recent_medals 可查。
    """
    points = total_points(session, uid)
    level, nxt = level_of(points)

    stats = medal_stats(session, uid)
    unlocked_now = {m["key"] for m in MEDALS if m["check"](stats)}
    stored = {
        row[0]
        for row in session.execute(
            sa_select(MedalUnlock.medal_key).where(MedalUnlock.user_id == uid)
        ).all()
    }
    for key in unlocked_now - stored:  # 新解锁补落库（写读路径，同事务）
        session.add(MedalUnlock(user_id=uid, medal_key=key))
    if unlocked_now - stored:
        session.flush()

    at_map = {
        key: at
        for key, at in session.execute(
            sa_select(MedalUnlock.medal_key, MedalUnlock.unlocked_at).where(
                MedalUnlock.user_id == uid
            )
        ).all()
    }
    medals = [_medal_item(m, m["key"] in unlocked_now, at_map.get(m["key"])) for m in MEDALS]

    recent_rows = session.exec(
        select(MedalUnlock)
        .where(MedalUnlock.user_id == uid)
        .order_by(MedalUnlock.unlocked_at.desc(), MedalUnlock.id.desc())
        .limit(3)
    ).all()
    recent_medals = [
        _medal_item(_MEDAL_BY_KEY[row.medal_key], True, row.unlocked_at)
        for row in recent_rows
        if row.medal_key in _MEDAL_BY_KEY
    ]

    return {
        "points": points,
        "level": level,
        "next": nxt,
        "levels": [_level_entry(*lv) for lv in LEVELS],
        "medals": medals,
        "recent_medals": recent_medals,
        "rules": rules_out(),
    }
