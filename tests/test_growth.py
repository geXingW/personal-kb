"""成长体系测试：知识分规则钩子 / 日上限 / 等级阈值 / 勋章判定与掩码 / growth/me 契约。

业务钩子走 REST 或直接调服务层（与 MCP 共用同一服务），流水断言用
get_connection 直查 point_ledger（不经过被测代码路径）；
等级 / 勋章的边界用直插流水构造精确分数。
"""
from datetime import datetime, time, timedelta, timezone

from sqlmodel import Session

from server.db.models import Document, Event, MedalUnlock, PointLedger
from server.db.session import engine, get_connection
from server.services import documents as documents_svc
from server.services.growth import LEVELS, MEDALS, RULES, award_points, level_of

TZ_BJ = timezone(timedelta(hours=8))
TZ_UTC = timezone.utc


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _ledger(uid: int, rule: str | None = None) -> list[dict]:
    """直连读 point_ledger（可选 rule 过滤）。"""
    conn = get_connection()
    try:
        if rule:
            rows = conn.execute(
                "SELECT * FROM point_ledger WHERE user_id = ? AND rule = ? ORDER BY id",
                (uid, rule),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM point_ledger WHERE user_id = ? ORDER BY id", (uid,)
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _add_points(uid: int, points: int, rule: str = "contribute", doc_id: int | None = None) -> None:
    """直插一条流水凑分（等级 / 勋章边界用）。"""
    with Session(engine) as s:
        s.add(PointLedger(user_id=uid, rule=rule, points=points, doc_id=doc_id))
        s.commit()


def _create(client, auth, title="测试文档", content="正文关键词美洲豹路由器"):
    r = client.post(
        "/api/documents", json={"title": title, "content": content}, headers=auth
    )
    assert r.status_code == 201, r.text
    return r.json()


class TestPointRules:
    """各规则分值与钩子落点（一次动作恰好一行流水，严防双加分）。"""

    def test_manual_create(self, client, user_a, auth_a):
        _create(client, auth_a)
        rows = _ledger(user_a["user"]["id"], "manual_create")
        assert len(rows) == 1 and rows[0]["points"] == 5
        assert len(_ledger(user_a["user"]["id"])) == 1  # 无其他规则混入

    def test_upload(self, client, user_a, auth_a):
        r = client.post(
            "/api/documents/upload",
            files={"file": ("笔记.md", "上传正文内容".encode("utf-8"))},
            headers=auth_a,
        )
        assert r.status_code == 201, r.text
        rows = _ledger(user_a["user"]["id"], "upload")
        assert len(rows) == 1 and rows[0]["points"] == 8
        assert rows[0]["doc_id"] == r.json()["id"]
        assert _ledger(user_a["user"]["id"], "manual_create") == []  # 上传不触发手动录入分

    def test_agent_create(self, client, user_a):
        """MCP 写入通道（source=agent）：直接调服务层（与 kb_add_document 同一函数）。"""
        with Session(engine) as s:
            documents_svc.create(
                s, user_a["user"]["id"], title="Agent 存档", content="c",
                content_type="markdown", tags=[], source="agent",
            )
            s.commit()
        rows = _ledger(user_a["user"]["id"], "agent_create")
        assert len(rows) == 1 and rows[0]["points"] == 3

    def test_contribute(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        assert client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a).status_code == 201
        rows = _ledger(user_a["user"]["id"], "contribute")
        assert len(rows) == 1 and rows[0]["points"] == 10 and rows[0]["doc_id"] == doc["id"]

    def test_share(self, client, user_a, auth_a):
        pid = client.post("/api/projects", json={"name": "P"}, headers=auth_a).json()["id"]
        doc = _create(client, auth_a)
        assert (
            client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a).status_code
            == 201
        )
        rows = _ledger(user_a["user"]["id"], "share")
        assert len(rows) == 1 and rows[0]["points"] == 5

    def test_liked_excludes_self_and_unlike_keeps(self, client, register, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a)
        assert client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a).status_code == 201
        # 自赞不给分（防刷）
        assert client.post(f"/api/documents/{doc['id']}/like", headers=auth_a).status_code == 200
        assert _ledger(user_a["user"]["id"], "liked") == []
        # 他人点赞：被赞者 +2
        assert client.post(f"/api/documents/{doc['id']}/like", headers=auth_b).status_code == 200
        rows = _ledger(user_a["user"]["id"], "liked")
        assert len(rows) == 1 and rows[0]["points"] == 2 and rows[0]["doc_id"] == doc["id"]
        # 取消点赞不扣分（演示语义）
        assert client.delete(f"/api/documents/{doc['id']}/like", headers=auth_b).status_code == 200
        assert len(_ledger(user_a["user"]["id"], "liked")) == 1

    def test_revoke_keeps_points(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert client.delete(f"/api/documents/{doc['id']}/contribute", headers=auth_a).status_code == 200
        assert len(_ledger(user_a["user"]["id"], "contribute")) == 1  # 撤回不扣分

    def test_searched_attribution(self, client, register, user_a, auth_a, user_b, auth_b):
        """被检索归因：命中文档 owner +1（带 doc_id）；检索者本人文档不计。"""
        doc_a = _create(client, auth_a, title="共享 A", content="独占词汇红鹳笔记本")
        doc_b = _create(client, auth_b, title="B 自己", content="独占词汇红鹳笔记本")
        client.post(f"/api/documents/{doc_a['id']}/contribute", headers=auth_a)
        client.post(f"/api/documents/{doc_b['id']}/contribute", headers=auth_b)

        r = client.post(
            "/api/search", json={"query": "红鹳笔记本", "scope": "shared", "top_k": 5},
            headers=auth_b,
        )
        assert r.status_code == 200, r.text
        assert {i["doc_id"] for i in r.json()["items"]} == {doc_a["id"], doc_b["id"]}

        rows_a = _ledger(user_a["user"]["id"], "searched")
        rows_b = _ledger(user_b["user"]["id"], "searched")
        assert len(rows_a) == 1 and rows_a[0]["doc_id"] == doc_a["id"] and rows_a[0]["points"] == 1
        assert rows_b == []  # B 检索自己的文档不计

        # per-doc 被检索次数 = searched 流水按 doc_id 计数
        conn = get_connection()
        try:
            n = conn.execute(
                "SELECT COUNT(*) FROM point_ledger WHERE rule = 'searched' AND doc_id = ?",
                (doc_a["id"],),
            ).fetchone()[0]
        finally:
            conn.close()
        assert n == 1


class TestDailyCaps:
    """日上限：达限后 award 静默跳过且流水不增。"""

    def test_share_daily_cap_50(self, client, user_a):
        uid = user_a["user"]["id"]
        with Session(engine) as s:
            results = [award_points(s, uid, "share") for _ in range(60)]
            s.commit()
        assert sum(r is not None for r in results) == 50
        assert len(_ledger(uid, "share")) == 50

    def test_agent_create_daily_cap_20(self, client, user_a):
        uid = user_a["user"]["id"]
        with Session(engine) as s:
            for _ in range(25):
                award_points(s, uid, "agent_create")
            s.commit()
        assert len(_ledger(uid, "agent_create")) == 20

    def test_no_cap_rules_unbounded(self, client, user_a):
        uid = user_a["user"]["id"]
        with Session(engine) as s:
            for _ in range(30):
                award_points(s, uid, "contribute")
            s.commit()
        assert len(_ledger(uid, "contribute")) == 30

    def test_unknown_rule_rejected(self, client, user_a):
        with Session(engine) as s:
            try:
                award_points(s, user_a["user"]["id"], "nope")
                raised = False
            except ValueError:
                raised = True
        assert raised


class TestLevels:
    """等级阈值边界（含 100→L2 / 1500→L4 / 20000→L7）。"""

    def test_level_of_boundaries(self):
        assert level_of(0)[0]["no"] == 1
        assert level_of(99)[0]["no"] == 1
        assert level_of(100)[0] == {"no": 2, "name": "幼苗", "min_points": 100}
        assert level_of(499)[0]["no"] == 2
        assert level_of(500)[0]["no"] == 3
        assert level_of(999)[0]["no"] == 3  # 999 ≥ 500 → L3 新芽
        assert level_of(1500)[0] == {"no": 4, "name": "成株", "min_points": 1500}
        assert level_of(3999)[0]["no"] == 4
        assert level_of(20000)[0] == {"no": 7, "name": "丰收", "min_points": 20000}
        assert level_of(20000)[1] is None  # L7 无下一级
        assert level_of(0)[1]["no"] == 2

    def test_growth_me_level_and_next(self, client, user_a, auth_a):
        uid = user_a["user"]["id"]
        _add_points(uid, 3420)
        body = client.get("/api/growth/me", headers=auth_a).json()
        assert body["points"] == 3420
        assert body["level"] == {"no": 4, "name": "成株", "min_points": 1500}
        assert body["next"] == {"no": 5, "name": "开花", "min_points": 4000}

    def test_growth_me_next_null_at_top(self, client, user_a, auth_a):
        _add_points(user_a["user"]["id"], 20000)
        assert client.get("/api/growth/me", headers=auth_a).json()["next"] is None


class TestMedals:
    def test_medal_definitions_complete(self):
        assert len(MEDALS) == 17
        assert len({m["key"] for m in MEDALS}) == 17
        assert len(LEVELS) == 7
        assert set(RULES) == {
            "contribute", "upload", "manual_create", "agent_create", "share", "liked", "searched",
        }
        rarities = {m["rarity"] for m in MEDALS}
        assert rarities == {"bronze", "silver", "purple", "gold"}
        assert sum(m["category"] == "隐藏彩蛋" for m in MEDALS) == 2

    def test_first_doc_medal(self, client, user_a, auth_a):
        _create(client, auth_a)
        medals = {m["key"]: m for m in client.get("/api/growth/me", headers=auth_a).json()["medals"]}
        assert medals["first_doc"]["unlocked"] is True
        assert medals["first_doc"]["unlocked_at"]  # 落库后有时间戳
        assert medals["prolific_writer"]["unlocked"] is False
        assert medals["prolific_writer"]["unlocked_at"] is None

    def test_hidden_medal_masked_until_unlocked(self, client, user_a, auth_a):
        medals = {m["key"]: m for m in client.get("/api/growth/me", headers=auth_a).json()["medals"]}
        assert medals["night_owl"]["condition"] == "？？？"
        assert medals["night_owl"]["name"] == "？？？"
        assert medals["old_friend"]["condition"] == "？？？"
        # 解锁后显示真实名称与条件（凌晨 2 点的 search 事件触发月下耕耘）
        with Session(engine) as s:
            night = datetime.combine(
                datetime.now(TZ_BJ).date(), time(2, 0), tzinfo=TZ_BJ
            ).astimezone(TZ_UTC)
            s.add(Event(user_id=user_a["user"]["id"], type="search", detail="{}", created_at=_iso(night)))
            s.commit()
        medals = {m["key"]: m for m in client.get("/api/growth/me", headers=auth_a).json()["medals"]}
        assert medals["night_owl"]["unlocked"] is True
        assert medals["night_owl"]["condition"] != "？？？"
        assert medals["night_owl"]["name"] == "月下耕耘"

    def test_old_friend_medal_via_stale_doc_searched(self, client, user_a, auth_a):
        """沉睡 90 天以上的文档被检索唤醒（直插旧文档 + searched 流水）。"""
        uid = user_a["user"]["id"]
        stale = datetime.now(TZ_UTC) - timedelta(days=91)
        with Session(engine) as s:
            doc = Document(
                owner_id=uid, title="旧文", content="c", tags="[]",
                created_at=_iso(stale), updated_at=_iso(stale),
            )
            s.add(doc)
            s.flush()
            s.add(PointLedger(user_id=uid, rule="searched", points=1, doc_id=doc.id))
            s.commit()
        medals = {m["key"]: m for m in client.get("/api/growth/me", headers=auth_a).json()["medals"]}
        assert medals["old_friend"]["unlocked"] is True

    def test_week_streak_medal(self, client, user_a, auth_a):
        uid = user_a["user"]["id"]
        with Session(engine) as s:
            for i in range(7):  # 近 7 天连续沉淀事件（北京时区逐日）
                day = datetime.now(TZ_BJ) - timedelta(days=6 - i)
                at = datetime.combine(day.date(), time(10, 0), tzinfo=TZ_BJ).astimezone(TZ_UTC)
                s.add(Event(user_id=uid, type="doc_create", detail="{}", created_at=_iso(at)))
            s.commit()
        medals = {m["key"]: m for m in client.get("/api/growth/me", headers=auth_a).json()["medals"]}
        assert medals["week_streak"]["unlocked"] is True
        assert medals["month_streak"]["unlocked"] is False

    def test_unlocks_persist_and_idempotent(self, client, user_a, auth_a):
        _create(client, auth_a)
        first = client.get("/api/growth/me", headers=auth_a).json()
        unlocked_keys = {m["key"] for m in first["medals"] if m["unlocked"]}
        conn = get_connection()
        try:
            n1 = conn.execute(
                "SELECT COUNT(*) FROM medal_unlocks WHERE user_id = ?", (user_a["user"]["id"],)
            ).fetchone()[0]
        finally:
            conn.close()
        assert n1 == len(unlocked_keys)  # 实时判定即已全部落库

        second = client.get("/api/growth/me", headers=auth_a).json()  # 再读一次不重复落库
        conn = get_connection()
        try:
            n2 = conn.execute(
                "SELECT COUNT(*) FROM medal_unlocks WHERE user_id = ?", (user_a["user"]["id"],)
            ).fetchone()[0]
        finally:
            conn.close()
        assert n2 == n1
        assert {m["key"] for m in second["medals"] if m["unlocked"]} == unlocked_keys

    def test_recent_medals_latest_three(self, client, user_a, auth_a):
        uid = user_a["user"]["id"]
        _create(client, auth_a)  # first_doc + manual_create 分
        with Session(engine) as s:  # 追加两枚已落库勋章（时间戳错开）
            s.add(MedalUnlock(user_id=uid, medal_key="first_contribute", unlocked_at=_iso(datetime.now(TZ_UTC) - timedelta(hours=2))))
            s.add(MedalUnlock(user_id=uid, medal_key="night_owl", unlocked_at=_iso(datetime.now(TZ_UTC) - timedelta(hours=1))))
            s.commit()
        body = client.get("/api/growth/me", headers=auth_a).json()
        recent = body["recent_medals"]
        assert 1 <= len(recent) <= 3
        assert {m["key"] for m in recent} == {"first_doc", "night_owl", "first_contribute"}
        stamps = [m["unlocked_at"] for m in recent]
        assert stamps == sorted(stamps, reverse=True)  # 倒序
        for m in recent:  # 同 medals 条目形状
            assert set(m.keys()) == {
                "key", "name", "rarity", "category", "condition", "unlocked", "unlocked_at",
            }
            assert m["unlocked"] is True


class TestGrowthEndpoint:
    def test_requires_auth(self, client):
        assert client.get("/api/growth/me").status_code == 401

    def test_response_shape(self, client, user_a, auth_a):
        body = client.get("/api/growth/me", headers=auth_a).json()
        assert set(body.keys()) == {
            "points", "level", "next", "levels", "medals", "recent_medals", "rules",
        }
        assert body["points"] == 0
        assert body["level"] == {"no": 1, "name": "种子", "min_points": 0}
        assert [lv["no"] for lv in body["levels"]] == list(range(1, 8))
        assert body["levels"][3] == {"no": 4, "name": "成株", "min_points": 1500}
        assert len(body["medals"]) == 17
        for m in body["medals"]:
            assert set(m.keys()) == {
                "key", "name", "rarity", "category", "condition", "unlocked", "unlocked_at",
            }
        assert [r["rule"] for r in body["rules"]] == list(RULES.keys())
        assert {"rule": "contribute", "action": "贡献文档到共享库", "points": 10, "daily_cap": None} in body["rules"]
        assert {"rule": "share", "action": "分享文档到项目", "points": 5, "daily_cap": 50} in body["rules"]
