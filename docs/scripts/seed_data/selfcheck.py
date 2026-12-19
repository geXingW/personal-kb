"""页面 × 关键指标自检：直接调后端统计函数或查库；任何一项不达标都记为失败（入口以非 0 状态退出）。"""
from __future__ import annotations

import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlmodel import Session, select

from server.api.stats import dashboard, my_stats
from server.db.models import Document, User
from server.services.events import EVENT_TYPES
from server.services.growth import MEDALS, RULES, level_of, medal_stats
from server.services.projects import list_for_user
from server.services.search import hybrid_search
from server.services.security import sha256_hex
from server.services.stats import top_queries

from .accounts import KEYS, USERS
from .plan import Plan
from .textutil import plain_text
from .timeutil import NIGHT_HOUR_MAX, TZ_BJ, iso

SAMPLE_QUERY = "迭代计划怎么排"
EXPECTED_LEVEL = {"zhangsan": 5, "lisi": 4, "wangwu": 3, "zhaoliu": 3, "sunqi": 2, "zhouba": 1}
EXPECTED_LOCKED = {"zhangsan": {"great_works", "human_ai"}}  # 著作等身（200 篇）、人机共智（100 篇 Agent 文档）


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str, bool]] = []
        self.failures: list[str] = []
        self.notes: list[str] = []

    def add(self, page: str, metric: str, target: str, actual, ok: bool) -> None:
        actual_s = actual if isinstance(actual, str) else fmt(actual)
        self.rows.append((page, metric, str(target), actual_s, bool(ok)))
        if not ok:
            self.failures.append(f"{page} · {metric}：目标 {target}，实际 {actual_s}")

    @property
    def ok(self) -> bool:
        return not self.failures


def fmt(value) -> str:
    if isinstance(value, dict):
        return "；".join(f"{k} {v}" for k, v in value.items())
    if isinstance(value, (list, tuple, set)):
        return "、".join(fmt(v) for v in sorted(value, key=str)) if value else "—"
    if isinstance(value, float):
        return f"{value:.3g}"
    return str(value)


def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def print_table(rows: list[tuple[str, str, str, str, bool]]) -> None:
    heads = ("页面", "关键指标", "目标", "实际", "结果")
    cells = [[str(c) for c in row[:4]] + ["通过" if row[4] else "不达标"] for row in rows]
    width = [_w(h) for h in heads]
    for row in cells:
        for j in range(len(heads)):
            width[j] = max(width[j], _w(row[j]))

    def line(parts: list[str]) -> str:
        return "  ".join(p + " " * (width[j] - _w(p)) for j, p in enumerate(parts)).rstrip()

    print(line(list(heads)))
    for row in cells:
        print(line(row))


def _q(session: Session, sql: str, **params):
    return session.execute(text(sql), params).all()


def _one(session: Session, sql: str, **params):
    return session.execute(text(sql), params).scalar_one()


def _longest_streak(days: set[date]) -> int:
    best = 0
    for d in days:
        if d - timedelta(days=1) in days:
            continue
        n, cur = 1, d
        while cur + timedelta(days=1) in days:
            n, cur = n + 1, cur + timedelta(days=1)
        best = max(best, n)
    return best


def _strict_desc(values: list[int]) -> bool:
    return all(a > b for a, b in zip(values, values[1:]))


def run_checks(session: Session, plan: Plan) -> Report:
    r = Report()
    clock = plan.clock
    today = clock.today
    now_iso = iso(datetime.now(TZ_BJ))  # 自检时刻：「不得晚于此刻」以真实当前时间为准（勋章落库时间就在此刻之前）
    d0_120 = (today - timedelta(days=119)).isoformat()
    d0_7 = (today - timedelta(days=6)).isoformat()
    users = {u.username: u for u in session.exec(select(User)).all()}
    zs = users["zhangsan"]

    # ======================= 文档 =======================
    per_owner = dict(_q(session, "SELECT u.username, COUNT(*) FROM documents d JOIN users u ON u.id = d.owner_id GROUP BY u.username"))
    per_owner = {u: per_owner.get(u, 0) for u in EXPECTED_LEVEL}
    total = sum(per_owner.values())
    r.add("文档", "文档总数", "150~180", total, 150 <= total <= 180)
    r.add("文档", "张三文档数（我的库每页 10 条）", "≥55（≥4 页）", per_owner["zhangsan"], per_owner["zhangsan"] >= 55)
    others = {u: n for u, n in per_owner.items() if u != "zhangsan"}
    r.add("文档", "其余每人文档数", "12~30", others, all(12 <= n <= 30 for n in others.values()))
    ctypes = {x[0] for x in _q(session, "SELECT DISTINCT content_type FROM documents")}
    r.add("文档", "content_type 覆盖", "markdown/text/pdf/docx", ctypes, {"markdown", "text", "pdf", "docx"} <= ctypes)
    srcs = {x[0] for x in _q(session, "SELECT DISTINCT source FROM documents")}
    r.add("文档", "source 覆盖", "manual/upload/agent", srcs, {"manual", "upload", "agent"} <= srcs)
    bad_len = bad_sum = 0
    for row in _q(session, "SELECT title, content, summary FROM documents"):
        if not (300 <= len(row[1]) <= 1200 and len(plain_text(row[1], row[0])) >= 300):
            bad_len += 1
        if not (80 <= len(row[2]) <= 120) or any(ch in row[2] for ch in "#*|`"):
            bad_sum += 1
    r.add("文档", "正文篇幅（原始 / 去标记纯文本）", "300~1200 字，全部达标", f"不达标 {bad_len} 篇", bad_len == 0)
    r.add("文档", "摘要（去 Markdown 的纯文本）", "80~120 字，全部达标", f"不达标 {bad_sum} 篇", bad_sum == 0)
    ages = [(clock.now - dp.created).days for dp in plan.docs.values() if dp.deleted is None]
    old_n = sum(1 for a in ages if a >= 95)
    r.add("文档", "建档时间跨度", "近 150 天内；含 95~150 天前的旧文档与今天 / 昨天",
          f"最旧 {max(ages)} 天前 · 旧文档 {old_n} 篇 · 今天 {ages.count(0)} 篇 · 昨天 {ages.count(1)} 篇",
          max(ages) <= 150 and old_n >= 3 and ages.count(0) >= 1 and ages.count(1) >= 1)

    # ======================= 时间：不得出现未来时间 =======================
    future = sum(
        _one(session, f"SELECT COUNT(*) FROM {table} WHERE {col} > :now", now=now_iso)
        for table, col in (
            ("events", "created_at"), ("documents", "created_at"), ("documents", "updated_at"),
            ("users", "created_at"), ("api_keys", "created_at"), ("api_keys", "last_used_at"),
            ("api_keys", "revoked_at"), ("projects", "created_at"), ("project_members", "joined_at"),
            ("doc_shares", "shared_at"), ("contributions", "shared_at"), ("doc_likes", "created_at"),
            ("point_ledger", "created_at"), ("medal_unlocks", "unlocked_at"),
        )
    )
    r.add("时间", "未来时间", "0 条", future, future == 0)

    # ======================= 共享 / 项目 =======================
    n_contrib = _one(session, "SELECT COUNT(*) FROM contributions")
    r.add("共享", "贡献到团队的文档", "约 45（40~50）", n_contrib, 40 <= n_contrib <= 50)
    week_new = _one(session, "SELECT COUNT(*) FROM contributions WHERE date(shared_at, '+8 hours') >= :d0", d0=d0_7)
    r.add("共享", "近 7 天新贡献（团队库角标）", "≥5", week_new, week_new >= 5)
    contrib_by = dict(_q(session, "SELECT u.username, COUNT(*) FROM contributions c JOIN users u ON u.id = c.owner_id GROUP BY u.username"))
    r.add("共享", "每人贡献数", "6 人都有贡献", {u: contrib_by.get(u, 0) for u in EXPECTED_LEVEL}, all(contrib_by.get(u, 0) > 0 for u in EXPECTED_LEVEL))
    projects = list_for_user(session, zs.id)
    n_projects = _one(session, "SELECT COUNT(*) FROM projects")
    r.add("项目", "项目总数 / 张三可见", "5~6 个；张三参与 ≥5", f"{n_projects} 个 / 张三 {len(projects)} 个", 5 <= n_projects <= 6 and len(projects) >= 5)
    members = _q(session, "SELECT p.name, COUNT(pm.id) FROM projects p JOIN project_members pm ON pm.project_id = p.id GROUP BY p.id")
    r.add("项目", "每个项目成员数", "3~6", {m[0]: m[1] for m in members}, all(3 <= m[1] <= 6 for m in members))
    zs_shared_projects = _one(
        session,
        "SELECT COUNT(DISTINCT ds.project_id) FROM doc_shares ds JOIN documents d ON d.id = ds.doc_id WHERE d.owner_id = :uid",
        uid=zs.id,
    )
    r.add("项目", "张三的文档被分享到的项目数", "≥3", zs_shared_projects, zs_shared_projects >= 3)
    n_shares = _one(session, "SELECT COUNT(*) FROM doc_shares")
    r.add("项目", "文档分享记录", "约 25（22~28）", n_shares, 22 <= n_shares <= 28)
    r.add("项目页", "项目卡：文档 / 成员 / 本周新增", "每个项目文档数 ≥1，本周新增 >0",
          {p["name"][:6]: f"{p['doc_count']}档/{p['member_count']}人/周+{p['week_new']}" for p in projects},
          all(p["doc_count"] >= 1 for p in projects) and sum(p["week_new"] for p in projects) > 0)

    # ======================= 点赞 =======================
    self_likes = _one(session, "SELECT COUNT(*) FROM doc_likes dl JOIN documents d ON d.id = dl.doc_id WHERE dl.user_id = d.owner_id")
    r.add("点赞", "自赞", "0", self_likes, self_likes == 0)
    zs_contrib_liked = _one(
        session,
        "SELECT COUNT(*) FROM doc_likes dl JOIN documents d ON d.id = dl.doc_id WHERE d.owner_id = :uid AND dl.user_id <> :uid "
        "AND EXISTS (SELECT 1 FROM contributions c WHERE c.doc_id = d.id)", uid=zs.id,
    )
    r.add("点赞", "张三已贡献文档被他人点赞", "≥120", zs_contrib_liked, zs_contrib_liked >= 120)
    zs_docs_liked = _one(
        session,
        "SELECT COUNT(*) FROM documents d WHERE d.owner_id = :uid AND EXISTS (SELECT 1 FROM contributions c WHERE c.doc_id = d.id) "
        "AND EXISTS (SELECT 1 FROM doc_likes dl WHERE dl.doc_id = d.id AND dl.user_id <> d.owner_id)", uid=zs.id,
    )
    r.add("点赞", "张三被点赞的已贡献文档篇数", "20~25", zs_docs_liked, 20 <= zs_docs_liked <= 25)
    received = dict(_q(session, "SELECT u.username, COUNT(*) FROM doc_likes dl JOIN documents d ON d.id = dl.doc_id JOIN users u ON u.id = d.owner_id GROUP BY u.username"))
    r.add("点赞", "每人累计被赞", "其他人都 >0", {u: received.get(u, 0) for u in EXPECTED_LEVEL}, all(received.get(u, 0) > 0 for u in EXPECTED_LEVEL))
    invisible_likes = _one(
        session,
        "SELECT COUNT(*) FROM doc_likes dl WHERE NOT EXISTS (SELECT 1 FROM contributions c WHERE c.doc_id = dl.doc_id AND c.shared_at <= dl.created_at)",
    )
    r.add("点赞", "点赞都发生在文档可见之后", "0 次违规", invisible_likes, invisible_likes == 0)

    # ======================= 事件 =======================
    all_types = {x[0] for x in _q(session, "SELECT DISTINCT type FROM events")}
    r.add("事件", "事件类型", "19 种全部出现", f"{len(all_types)} 种", all_types == set(EVENT_TYPES))
    win_types = {x[0] for x in _q(session, "SELECT DISTINCT type FROM events WHERE date(created_at, '+8 hours') >= :d0", d0=d0_120)}
    missing_win = set(EVENT_TYPES) - win_types
    r.add("事件", "近 120 天内的事件类型", "19 种（register 随账号创建时间，在窗口外）",
          f"{len(win_types)} 种" + (f"，窗口外：{'、'.join(sorted(missing_win))}" if missing_win else ""),
          not (missing_win - {"register"}))
    n_events = _one(session, "SELECT COUNT(*) FROM events")
    by_day = _q(session, "SELECT date(created_at, '+8 hours') AS d, COUNT(*) FROM events WHERE date(created_at, '+8 hours') >= :d0 GROUP BY d", d0=d0_120)
    wd = [c for d, c in by_day if date.fromisoformat(d).weekday() < 5]
    we = [c for d, c in by_day if date.fromisoformat(d).weekday() >= 5]
    wd_avg, we_avg = sum(wd) / len(wd), (sum(we) / len(we)) if we else 0.0
    r.add("事件", "事件总数 / 工作日与周末日均", "工作日明显多于周末", f"{n_events} 条 · 工作日 {wd_avg:.0f} / 周末 {we_avg:.0f}",
          wd_avg > we_avg * 1.5)
    hours = dict(_q(session, "SELECT CAST(strftime('%H', created_at, '+8 hours') AS INTEGER) AS h, COUNT(*) FROM events GROUP BY h"))
    n_all = sum(hours.values())
    main_share = sum(c for h, c in hours.items() if 8 <= h <= 21) / n_all
    night = sum(c for h, c in hours.items() if h < NIGHT_HOUR_MAX)
    r.add("事件", "小时分布", "8~21 点为主，另有少量 0~5 点", f"8~21 点 {main_share:.0%} · 0~5 点 {night} 条（{night / n_all:.1%}）",
          main_share >= 0.8 and night > 0 and night / n_all < 0.08)
    zs_days = {date.fromisoformat(d) for (d,) in _q(
        session, "SELECT DISTINCT date(created_at, '+8 hours') FROM events WHERE user_id = :uid AND type IN ('doc_create', 'upload')", uid=zs.id
    )}
    zs_streak = _longest_streak(zs_days)
    r.add("事件", "张三连续沉淀天数（每天有建档或上传）", "≥30", zs_streak, zs_streak >= 30)
    bad_search = _one(
        session,
        "SELECT COUNT(*) FROM events WHERE type = 'search' AND ("
        "json_extract(detail, '$.query') IS NULL OR json_extract(detail, '$.scope') IS NULL "
        "OR json_extract(detail, '$.mode') IS NULL OR json_extract(detail, '$.hits') IS NULL "
        "OR json_extract(detail, '$.took_ms') IS NULL OR json_extract(detail, '$.doc_ids') IS NULL "
        "OR json_extract(detail, '$.hits') <> json_array_length(json_extract(detail, '$.doc_ids')))"
    )
    dangling = _one(
        session,
        "SELECT COUNT(*) FROM events e, json_each(json_extract(e.detail, '$.doc_ids')) je "
        "WHERE e.type = 'search' AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = je.value)",
    )
    r.add("事件", "search 事件 detail（query/scope/mode/hits/took_ms/doc_ids）", "结构完整、与命中一致",
          f"异常 {bad_search} 条 · 悬空 doc_id {dangling} 条", bad_search == 0 and dangling == 0)

    # ======================= 高频检索词 =======================
    hot = top_queries(session, d0_7, today.isoformat(), limit=20)
    counts = [x["count"] for x in hot]
    r.add("检索词", "近 7 天不同查询词", "8~10 个", len(hot), 8 <= len(hot) <= 10)
    r.add("检索词", "近 7 天次数梯度", "严格递减", "，".join(f"{x['query']} {x['count']}" for x in hot), _strict_desc(counts))
    hot_168h = {x[0] for x in _q(session, "SELECT DISTINCT json_extract(detail, '$.query') FROM events WHERE type = 'search' AND created_at >= :t", t=iso(clock.now - timedelta(days=7)))}
    r.add("检索词", "按近 168 小时口径的不同查询词", "8~10 个", len(hot_168h), 8 <= len(hot_168h) <= 10)

    # ======================= 热门文档与旧文档 =======================
    hot_doc = _one(
        session,
        "SELECT COALESCE(MAX(c), 0) FROM (SELECT COUNT(*) AS c FROM point_ledger WHERE user_id = :uid AND rule = 'searched' GROUP BY doc_id)",
        uid=zs.id,
    )
    r.add("热门文档", "张三单篇被他人检索次数", "≥120", hot_doc, hot_doc >= 120)
    cutoff = iso(clock.now - timedelta(days=90))
    old_hits = _one(
        session,
        "SELECT COUNT(DISTINCT pl.doc_id) FROM point_ledger pl JOIN documents d ON d.id = pl.doc_id WHERE pl.rule = 'searched' AND d.created_at <= :cutoff",
        cutoff=cutoff,
    )
    r.add("热门文档", "被检索命中的 90 天前旧文档", "≥1 篇", f"{old_hits} 篇", old_hits >= 1)

    # ======================= API Key =======================
    key_rows = _q(session, "SELECT u.username, k.name, k.created_at, k.last_used_at, k.revoked_at FROM api_keys k JOIN users u ON u.id = k.user_id ORDER BY k.id")
    zs_keys = {name: revoked for user, name, _c, _l, revoked in key_rows if user == "zhangsan"}
    zs_ok = (
        zs_keys.get("AI 助手") is None and zs_keys.get("Claude Desktop") is None
        and zs_keys.get("Cursor") is not None and len(zs_keys) == 3
    )
    r.add("API Key", "张三的密钥", "AI 助手、Claude Desktop 生效；Cursor 已吊销",
          "；".join(f"{n}{'（已吊销）' if rv else ''}" for n, rv in zs_keys.items()), zs_ok)
    # 内置演示密钥：库里的前缀与哈希须由公开明文按认证同款算法得到（deps / MCP 中间件比对的就是 sha256_hex(明文)），且未吊销
    for k in KEYS:
        if k.plaintext is None:
            continue
        built_in = _q(
            session,
            "SELECT k.key_prefix, k.key_hash FROM api_keys k JOIN users u ON u.id = k.user_id "
            "WHERE u.username = :uname AND k.name = :name AND k.revoked_at IS NULL",
            uname=k.username, name=k.name,
        )
        matched = len(built_in) == 1 and tuple(built_in[0]) == (k.plaintext[:12], sha256_hex(k.plaintext))
        r.add("API Key", "内置演示密钥可直接使用", f"{k.username} · {k.name} 生效，前缀与哈希和公开明文一致",
              "一致" if matched else f"不一致（生效 {len(built_in)} 把）", matched)
    bad_keys = sum(1 for _u, _n, c, l, rv in key_rows if not (c < l) or (rv is not None and not (l < rv)))
    r.add("API Key", "最近使用晚于创建（吊销前）", "全部满足", f"异常 {bad_keys} 把", bad_keys == 0)
    key_cnt = Counter(user for user, *_ in key_rows)
    r.add("API Key", "其余每人的密钥数", "各 1~2 把", {u: key_cnt.get(u, 0) for u in EXPECTED_LEVEL if u != "zhangsan"},
          all(1 <= key_cnt.get(u, 0) <= 2 for u in EXPECTED_LEVEL if u != "zhangsan"))

    # ======================= 积分：由事件推导、口径一致 =======================
    n_rule = dict(_q(session, "SELECT rule, COUNT(*) FROM point_ledger GROUP BY rule"))
    n_rule = {k: n_rule.get(k, 0) for k in ("manual_create", "agent_create", "upload", "contribute", "share", "liked", "searched")}
    ev_rule = {
        # 建档类流水只对应「现存文档」：文档被删除时流水随外键级联消失（与线上一致），事件则保留
        "manual_create": _one(session, "SELECT COUNT(*) FROM events e WHERE type = 'doc_create' AND json_extract(detail, '$.source') = 'manual' AND EXISTS (SELECT 1 FROM documents d WHERE d.id = e.doc_id)"),
        "agent_create": _one(session, "SELECT COUNT(*) FROM events e WHERE type = 'doc_create' AND json_extract(detail, '$.source') = 'agent' AND EXISTS (SELECT 1 FROM documents d WHERE d.id = e.doc_id)"),
        "upload": _one(session, "SELECT COUNT(*) FROM events e WHERE type = 'upload' AND EXISTS (SELECT 1 FROM documents d WHERE d.id = e.doc_id)"),
        "contribute": _one(session, "SELECT COUNT(*) FROM events WHERE type = 'contribute'"),
        "share": _one(session, "SELECT COUNT(*) FROM events WHERE type = 'doc_share'"),
        "liked": _one(session, "SELECT COUNT(*) FROM events e JOIN documents d ON d.id = e.doc_id WHERE e.type = 'like' AND e.user_id <> d.owner_id"),
        "searched": _one(
            session,
            "SELECT COUNT(*) FROM events e, json_each(json_extract(e.detail, '$.doc_ids')) je "
            "WHERE e.type = 'search' AND EXISTS (SELECT 1 FROM documents d WHERE d.id = je.value AND d.owner_id <> e.user_id)",
        ),
    }
    r.add("积分", "流水行数 = 对应事件数（七条规则逐条对账；建档类只对应现存文档）",
          "逐条相等", {k: f"{n_rule[k]}/{ev_rule[k]}" for k in n_rule}, all(n_rule[k] == ev_rule[k] for k in n_rule))
    pts_rows = _q(session, "SELECT rule, points, COUNT(*) FROM point_ledger GROUP BY rule, points")
    bad_pts = [f"{rule}={pts}" for rule, pts, _c in pts_rows if RULES[rule]["points"] != pts]
    r.add("积分", "每行分值与规则表一致", "全部一致", bad_pts or "一致", not bad_pts)
    over_cap = _one(
        session,
        "SELECT COUNT(*) FROM (SELECT user_id, rule, date(created_at, '+8 hours') AS d, COUNT(*) AS c FROM point_ledger "
        "WHERE rule IN ('agent_create', 'share') GROUP BY user_id, rule, d "
        "HAVING (rule = 'agent_create' AND c > 20) OR (rule = 'share' AND c > 50))"
    )
    r.add("积分", "日上限（agent_create ≤20 / share ≤50）", "无超限", over_cap, over_cap == 0)

    # ======================= 各用户：积分 / 等级 / 勋章 =======================
    pts = {u.username: _one(session, "SELECT COALESCE(SUM(points), 0) FROM point_ledger WHERE user_id = :uid", uid=u.id) for u in users.values()}
    doc_n = dict(_q(session, "SELECT u.username, COUNT(*) FROM documents d JOIN users u ON u.id = d.owner_id GROUP BY u.username"))
    r.add("成长", "各用户文档 / 积分 / 等级", "张三 L5、李四 L4、王五 L3、赵六 L3、孙七 L2、周八 L1",
          {u: f"{doc_n.get(u, 0)} 篇 / {pts.get(u, 0)} 分 / L{level_of(pts.get(u, 0))[0]['no']}" for u in EXPECTED_LEVEL},
          all(level_of(pts.get(u, 0))[0]["no"] == lv for u, lv in EXPECTED_LEVEL.items()))
    unlocked: dict[str, set[str]] = {}
    stored: dict[str, set[str]] = {}
    for u in users.values():
        stats = medal_stats(session, u.id)
        unlocked[u.username] = {m["key"] for m in MEDALS if m["check"](stats)}
        stored[u.username] = {k for (k,) in _q(session, "SELECT medal_key FROM medal_unlocks WHERE user_id = :uid", uid=u.id)}
    counts = {u: len(unlocked[u]) for u in EXPECTED_LEVEL}
    r.add("成长", "medal_unlocks 与实时判定一致", "逐人一致", "一致" if all(unlocked[u] == stored[u] for u in users) else "不一致",
          all(unlocked[u] == stored[u] for u in users))
    locked = {m["key"] for m in MEDALS} - unlocked["zhangsan"]
    names = {m["key"]: m["name"] for m in MEDALS}
    r.add("成长", "张三解锁 / 未解锁", "15 枚；未解锁仅「著作等身」「人机共智」",
          f"{counts['zhangsan']} 枚；未解锁：{'、'.join(names[k] for k in sorted(locked))}",
          counts["zhangsan"] == 15 and locked == EXPECTED_LOCKED["zhangsan"])
    r.add("成长", "其余用户解锁数", "各不相同", {u: counts[u] for u in EXPECTED_LEVEL if u != "zhangsan"},
          len({counts[u] for u in EXPECTED_LEVEL}) == len(EXPECTED_LEVEL))

    # ======================= 个人统计（GET /api/stats/me 的口径） =======================
    me = my_stats(user=zs, session=session)
    r.add("个人统计", "总文档 / 本月新增 / 贡献 / 累计检索 / 标签数", "全部 >0",
          f"{me['total_docs']} / {me['month_writes']} / {me['contributing']} / {me['total_searches']} / {me['distinct_tags']}",
          all(me[k] > 0 for k in ("total_docs", "month_writes", "contributing", "total_searches", "distinct_tags")))
    tr = me["trend"]
    r.add("个人统计", "近 30 天检索 / 写入曲线有数的天数", "≥25 / ≥25",
          f"{sum(1 for x in tr['search'] if x)} / {sum(1 for x in tr['write'] if x)}（共 {len(tr['days'])} 天）",
          sum(1 for x in tr["search"] if x) >= 25 and sum(1 for x in tr["write"] if x) >= 25)
    r.add("个人统计", "高频检索词 TOP5 / 来源构成", "5 条；三种来源都 >0",
          f"{len(me['top_queries'])} 条；" + "，".join(f"{x['source']} {x['count']}" for x in me["source_breakdown"]),
          len(me["top_queries"]) == 5 and all(x["count"] > 0 for x in me["source_breakdown"]))
    recent_ok = len(me["recent_events"]) == 10 and all(x["created_at"] <= now_iso for x in me["recent_events"])
    r.add("个人统计", "最近动态", "10 条且均为过去时间", f"{len(me['recent_events'])} 条", recent_ok)

    # ======================= 全局看板（GET /api/stats/dashboard） =======================
    for days in ("30", "90"):
        d = dashboard(days=days, user=zs, session=session)
        series = [s + w for s, w in zip(d["trend"]["search"], d["trend"]["docs"])]
        r.add(f"全局看板 {days} 天", "趋势窗口每天有数", f"{days} 天全部 >0",
              f"{sum(1 for x in series if x)}/{len(series)} 天", len(series) == int(days) and all(x > 0 for x in series))
    d30 = dashboard(days="30", user=zs, session=session)
    r.add("全局看板", "成员 / 文档 / 贡献 / 今日检索", "全部 >0",
          f"{d30['members']} / {d30['total_docs']} / {d30['total_contributions']} / {d30['today_searches']}",
          all(d30[k] > 0 for k in ("members", "total_docs", "total_contributions", "today_searches")))
    act = [x["count"] for x in d30["top_active"]]
    r.add("全局看板", "今日检索 TOP5", "5 人，次数有梯度", "，".join(f"{x['display_name']} {x['count']}" for x in d30["top_active"]),
          len(act) == 5 and act[0] > act[-1] and act == sorted(act, reverse=True))
    rank = d30["contrib_rank"]
    r.add("全局看板", "贡献榜（接口取前 5）", "5 人，贡献数递减", "，".join(f"{x['display_name']} {x['contributions']} 篇 L{x['level']['no']}" for x in rank),
          len(rank) == 5 and [x["contributions"] for x in rank] == sorted((x["contributions"] for x in rank), reverse=True))
    contrib_users = {x[0] for x in _q(session, "SELECT DISTINCT owner_id FROM contributions")}
    r.add("全局看板", "贡献榜 6 人口径（查库）", "6 人都有积分且不是 0 分 L1",
          {u: f"{contrib_by.get(u, 0)} 篇 / {pts.get(u, 0)} 分 / L{level_of(pts.get(u, 0))[0]['no']}" for u in EXPECTED_LEVEL},
          len(contrib_users) == 6 and all(pts.get(u, 0) > 0 for u in EXPECTED_LEVEL))
    liked5 = d30["top_liked_docs"]
    r.add("全局看板", "获赞文档 TOP5", "5 条，获赞 >0",
          "；".join(f"{x['title'][:12]} 赞{x['like_count']} 检索{x['retrieved']}" for x in liked5),
          len(liked5) == 5 and all(x["like_count"] > 0 for x in liked5))
    tq = d30["top_queries"]
    r.add("全局看板", "高频检索词 TOP5", "5 条", "，".join(f"{x['query']} {x['count']}" for x in tq), len(tq) == 5)

    # ======================= 检索抽查：示例问题 =======================
    nested = session.begin_nested()  # 检索会写 search 事件与被检索流水：只在保存点内执行后回滚，不留痕
    try:
        res = hybrid_search(session, zs.id, SAMPLE_QUERY, scope="all", top_k=5)
    finally:
        nested.rollback()
    session.rollback()
    matched = []
    for item in res["items"]:
        doc = session.get(Document, item["doc_id"])
        body = (doc.title + doc.content) if doc else item["title"] + item["snippet"]
        if "迭代计划" in body:
            matched.append(item["title"])
    r.add("检索抽查", f"「{SAMPLE_QUERY}」", "混合检索，命中 ≥2 篇标题 / 正文对得上",
          f"{res['search_mode']} · 命中 {res['total']} 条 · 对得上 {len(matched)} 篇（{res['took_ms']} ms）",
          res["search_mode"] == "hybrid" and res["total"] >= 2 and len(matched) >= 2)
    r.notes.append("检索结果 TOP：" + "｜".join(f"{it['title']}（{it['owner_name']}，相关度 {it['score']}）" for it in res["items"]))
    return r

