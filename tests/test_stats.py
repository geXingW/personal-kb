"""个人统计 /api/stats/me 与全局看板 /api/stats/dashboard 测试。

事件按需直接 Session 插入（含回溯 created_at），验证北京日期聚合与 30 天趋势分桶。
"""
import json
from datetime import datetime, time, timedelta, timezone

from sqlmodel import Session

from server.db.models import Event
from server.db.session import engine

TZ_BJ = timezone(timedelta(hours=8))
TZ_UTC = timezone.utc


def _iso(dt: datetime) -> str:
    """与 utcnow_iso 同格式（毫秒精度 ISO UTC 文本）。"""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _now_iso() -> str:
    return _iso(datetime.now(TZ_UTC))


def _bj_at(day_offset: int, hour: int = 10) -> str:
    """北京日期（今天 - day_offset）hour 点整对应的 UTC ISO 文本。"""
    day = datetime.now(TZ_BJ).date() - timedelta(days=day_offset)
    return _iso(datetime.combine(day, time(hour, 0), tzinfo=TZ_BJ).astimezone(TZ_UTC))


def _add_events(user_id: int, specs: list[tuple[str, str, dict]]) -> None:
    with Session(engine) as s:
        for type_, created_at, detail in specs:
            s.add(
                Event(
                    user_id=user_id,
                    type=type_,
                    detail=json.dumps(detail, ensure_ascii=False),
                    created_at=created_at,
                )
            )
        s.commit()


class TestMyStats:
    def test_me_stats_full(self, client, user_a, auth_a, user_b, auth_b):
        uid_a, uid_b = user_a["user"]["id"], user_b["user"]["id"]

        # A：2 篇手动 + 1 篇上传 + 贡献 1 篇（upload 事件由端点产生）
        doc_ids = []
        for title, tags in (("文档一", ["AI", "检索"]), ("文档二", ["db", "AI"])):
            r = client.post(
                "/api/documents",
                json={"title": title, "content": "正文", "tags": tags},
                headers=auth_a,
            )
            assert r.status_code == 201, r.text
            doc_ids.append(r.json()["id"])
        up = client.post(
            "/api/documents/upload",
            files={"file": ("上传笔记.md", "上传正文".encode("utf-8"))},
            headers=auth_a,
        )
        assert up.status_code == 201
        assert client.post(f"/api/documents/{doc_ids[1]}/contribute", headers=auth_a).status_code == 201

        # A 的回溯事件：今日 3 条 search、10 天前 2 条、35 天前 1 条（窗口外）；
        # 写入事件 today-5（doc_create）、today-2（upload）
        _add_events(uid_a, [
            ("search", _bj_at(0, 10), {"query": "q1", "scope": "all"}),
            ("search", _now_iso(), {"query": "q2"}),
            ("search", _now_iso(), {"query": "q3"}),
            ("search", _bj_at(10), {"query": "q4"}),
            ("search", _bj_at(10, 11), {"query": "q5"}),
            ("search", _bj_at(35), {"query": "窗口外"}),
            ("doc_create", _bj_at(5), {"title": "回溯创建", "source": "manual"}),
            ("upload", _bj_at(2), {"title": "回溯上传", "source": "upload"}),
        ])
        _add_events(uid_b, [
            ("search", _now_iso(), {"query": "b1"}),
            ("search", _now_iso(), {"query": "b2"}),
        ])

        r = client.get("/api/stats/me", headers=auth_a)
        assert r.status_code == 200, r.text
        body = r.json()

        assert body["total_docs"] == 3
        assert body["total_searches"] == 6  # 3 今日 + 2 十天前 + 1 窗口外（不限时段全量）
        # 端点产生的 3 条写入恒在本月；回溯 2 条是否跨月取决于运行日期
        assert 3 <= body["month_writes"] <= 5
        assert body["contributing"] == 1
        assert body["distinct_tags"] == 3  # AI/检索/db（上传文档无标签）
        assert body["source_breakdown"] == [
            {"source": "manual", "count": 2},
            {"source": "upload", "count": 1},
            {"source": "agent", "count": 0},
        ]

        trend = body["trend"]
        assert len(trend["days"]) == 30
        assert len(trend["search"]) == 30 and len(trend["write"]) == 30
        assert trend["days"][-1] == datetime.now(TZ_BJ).strftime("%m-%d")  # 今天收尾
        assert sum(trend["search"]) == 5  # 35 天前那条不在 30 天窗口内
        assert trend["search"][-1] == 3  # 今日 3 条
        assert trend["write"][-1] == 3  # 2 doc_create + 1 upload（端点产生，落在今天）
        assert trend["write"][-3] == 1  # today-2 回溯 upload
        assert trend["write"][-6] == 1  # today-5 回溯 doc_create

        recent = body["recent_events"]
        # A 的事件共 13 条（register1+doc_create2+upload1+contribute1+search6+回溯2），只取 10
        assert len(recent) == 10
        assert recent[0]["type"] == "search"
        assert isinstance(recent[0]["detail"], dict) and "query" in recent[0]["detail"]
        created = [e["created_at"] for e in recent]
        assert created == sorted(created, reverse=True)  # 新在前

    def test_me_empty_user(self, client, user_a, auth_a):
        r = client.get("/api/stats/me", headers=auth_a)
        assert r.status_code == 200
        body = r.json()
        assert body["total_docs"] == 0 and body["total_searches"] == 0
        assert body["contributing"] == 0 and body["distinct_tags"] == 0
        assert len(body["trend"]["days"]) == 30
        assert len(body["recent_events"]) == 1  # 注册即记 1 条 register 事件
        assert body["recent_events"][0]["type"] == "register"
        assert body["source_breakdown"] == [
            {"source": "manual", "count": 0},
            {"source": "upload", "count": 0},
            {"source": "agent", "count": 0},
        ]

    def test_me_requires_auth(self, client):
        assert client.get("/api/stats/me").status_code == 401
        assert client.get("/api/stats/dashboard").status_code == 401

    def test_me_top_queries(self, client, user_a, auth_a, user_b, auth_b):
        """个人近 30 天检索词 TOP5（user 过滤；无 query 跳过；窗口外不计）。"""
        uid_a, uid_b = user_a["user"]["id"], user_b["user"]["id"]
        _add_events(uid_a, [
            ("search", _now_iso(), {"query": "q1"}),
            ("search", _now_iso(), {"query": "q1"}),
            ("search", _now_iso(), {"query": "q1"}),
            ("search", _now_iso(), {"query": "q2"}),
            ("search", _now_iso(), {}),
            ("search", _bj_at(35), {"query": "q_old"}),  # 30 天窗口外
        ])
        _add_events(uid_b, [("search", _now_iso(), {"query": "q1"}) for _ in range(2)])

        me_a = client.get("/api/stats/me", headers=auth_a).json()["top_queries"]
        assert me_a == [{"query": "q1", "count": 3}, {"query": "q2", "count": 1}]
        me_b = client.get("/api/stats/me", headers=auth_b).json()["top_queries"]
        assert me_b == [{"query": "q1", "count": 2}]


class TestDashboard:
    def test_dashboard_full(self, client, user_a, auth_a, user_b, auth_b):
        uid_a, uid_b = user_a["user"]["id"], user_b["user"]["id"]

        r = client.post(
            "/api/documents",
            json={"title": "共享文档", "content": "c", "tags": ["t"]},
            headers=auth_a,
        )
        shared_id = r.json()["id"]
        assert (
            client.post("/api/documents", json={"title": "B的私有", "content": "c"}, headers=auth_b)
        ).status_code == 201
        assert client.post(f"/api/documents/{shared_id}/contribute", headers=auth_a).status_code == 201

        # 今日 search：A 3 条、B 1 条
        _add_events(uid_a, [("search", _now_iso(), {"query": "a1"}) for _ in range(3)])
        _add_events(uid_b, [("search", _now_iso(), {"query": "b1"})])

        r = client.get("/api/stats/dashboard", headers=auth_b)  # A9 普通成员可见
        assert r.status_code == 200, r.text
        body = r.json()

        assert body["members"] == 2
        assert body["total_docs"] == 2
        assert body["total_contributions"] == 1
        assert body["today_searches"] == 4
        assert body["top_active"] == [
            {"display_name": "Alice", "count": 3},
            {"display_name": "Bob", "count": 1},
        ]
        # 贡献榜新契约：post / likes_received / retrieved（流水派生）/ level（积分派生）
        # A 积分 = manual_create 5 + contribute 10 = 15 → L1 种子
        assert body["contrib_rank"] == [
            {
                "display_name": "Alice", "post": "", "contributions": 1,
                "likes_received": 0, "retrieved": 0,
                "level": {"no": 1, "name": "种子"},
            }
        ]

        assert body["days"] == 30  # 默认窗口回显
        trend = body["trend"]
        assert len(trend["days"]) == 30
        assert len(trend["search"]) == 30 and len(trend["docs"]) == 30
        assert sum(trend["search"]) == 4
        assert trend["docs"][-1] == 2  # A、B 各 1 条今日 doc_create


class TestDashboardWindows:
    """days 窗口参数化与 top_queries / top_liked_docs / contrib_rank 扩展契约。"""

    def test_days_90_window(self, client, user_a, auth_a):
        _add_events(user_a["user"]["id"], [
            ("search", _bj_at(40), {"query": "老词"}),
            ("search", _now_iso(), {"query": "新词"}),
        ])
        r = client.get("/api/stats/dashboard?days=90", headers=auth_a)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["days"] == 90
        assert len(body["trend"]["days"]) == 90
        assert sum(body["trend"]["search"]) == 2  # 40 天前那条只在 90 天窗口内
        assert {"query": "老词", "count": 1} in body["top_queries"]

        body30 = client.get("/api/stats/dashboard", headers=auth_a).json()
        assert body30["days"] == 30
        assert sum(body30["trend"]["search"]) == 1  # 30 天窗口不含 40 天前
        assert all(q["query"] != "老词" for q in body30["top_queries"])

    def test_days_validation(self, client, user_a, auth_a):
        assert client.get("/api/stats/dashboard?days=7", headers=auth_a).status_code == 400
        assert client.get("/api/stats/dashboard?days=abc", headers=auth_a).status_code == 400

    def test_top_queries_aggregation(self, client, user_a, auth_a):
        uid = user_a["user"]["id"]
        _add_events(uid, [
            ("search", _now_iso(), {"query": "代码评审规范"}) for _ in range(3)
        ] + [
            ("search", _now_iso(), {"query": "向量检索"}) for _ in range(2)
        ] + [
            ("search", _now_iso(), {"query": "周报"}),
            ("search", _now_iso(), {}),  # detail 无 query：跳过
            ("search", _now_iso(), {"query": ""}),  # 空 query：跳过
            ("doc_create", _now_iso(), {"query": "不该出现"}),  # 非 search 事件：跳过
        ])
        body = client.get("/api/stats/dashboard", headers=auth_a).json()
        assert body["top_queries"] == [
            {"query": "代码评审规范", "count": 3},
            {"query": "向量检索", "count": 2},
            {"query": "周报", "count": 1},
        ]

    def test_top_liked_docs(self, client, register, user_a, auth_a, user_b, auth_b):
        # 两篇已贡献文档：doc1 获 2 赞（A 自赞 + B 赞）、doc2 获 1 赞（B 赞）
        def _contributed(title):
            r = client.post(
                "/api/documents", json={"title": title, "content": "c", "tags": ["防疫"]},
                headers=auth_a,
            )
            doc_id = r.json()["id"]
            assert client.post(f"/api/documents/{doc_id}/contribute", headers=auth_a).status_code == 201
            return doc_id

        doc1 = _contributed("代码评审规范 SOP")
        doc2 = _contributed("选型笔记")
        client.post(f"/api/documents/{doc1}/like", headers=auth_a)
        client.post(f"/api/documents/{doc1}/like", headers=auth_b)
        client.post(f"/api/documents/{doc2}/like", headers=auth_b)

        from server.db.models import PointLedger
        from server.db.session import engine as _engine
        from sqlmodel import Session as _Session
        with _Session(_engine) as s:  # retrieved 来自 searched 流水行数
            for _ in range(3):
                s.add(PointLedger(user_id=user_a["user"]["id"], rule="searched", points=1, doc_id=doc1))
            s.add(PointLedger(user_id=user_a["user"]["id"], rule="searched", points=1, doc_id=doc2))
            s.commit()

        body = client.get("/api/stats/dashboard", headers=auth_a).json()
        assert body["top_liked_docs"] == [
            {
                "doc_id": doc1, "title": "代码评审规范 SOP", "owner_name": "Alice",
                "like_count": 2, "retrieved": 3, "tags": ["防疫"],
            },
            {
                "doc_id": doc2, "title": "选型笔记", "owner_name": "Alice",
                "like_count": 1, "retrieved": 1, "tags": ["防疫"],
            },
        ]

    def test_contrib_rank_extended_fields(self, client, register, user_a, auth_a, user_b, auth_b):
        client.put("/api/me", json={"post": "项目经理"}, headers=auth_a)
        r = client.post(
            "/api/documents", json={"title": "共享", "content": "c"}, headers=auth_a
        )
        doc_id = r.json()["id"]
        assert client.post(f"/api/documents/{doc_id}/contribute", headers=auth_a).status_code == 201
        assert client.post(f"/api/documents/{doc_id}/like", headers=auth_b).status_code == 200

        from server.db.models import PointLedger
        from server.db.session import engine as _engine
        from sqlmodel import Session as _Session
        with _Session(_engine) as s:  # 直插流水：2 次被检索 + 500 分凑 L3
            for _ in range(2):
                s.add(PointLedger(user_id=user_a["user"]["id"], rule="searched", points=1, doc_id=doc_id))
            s.add(PointLedger(user_id=user_a["user"]["id"], rule="contribute", points=500))
            s.commit()

        body = client.get("/api/stats/dashboard", headers=auth_a).json()
        # A 积分 = 5 + 10 + 2 + 500 = 517 → L3 新芽
        assert body["contrib_rank"] == [
            {
                "display_name": "Alice", "post": "项目经理", "contributions": 1,
                "likes_received": 1, "retrieved": 2,
                "level": {"no": 3, "name": "新芽"},
            }
        ]


class TestHotQueries:
    def test_hot_queries_default_and_windows(self, client, user_a, auth_a):
        uid = user_a["user"]["id"]
        _add_events(uid, [
            ("search", _now_iso(), {"query": "热词一"}) for _ in range(3)
        ] + [
            ("search", _bj_at(20), {"query": "半月前的词"}) for _ in range(2)
        ])
        r = client.get("/api/stats/hot-queries", headers=auth_a)
        assert r.status_code == 200, r.text
        assert r.json() == {"days": 7, "items": [{"query": "热词一", "count": 3}]}

        r30 = client.get("/api/stats/hot-queries?days=30", headers=auth_a)
        assert r30.json()["days"] == 30
        assert r30.json()["items"] == [
            {"query": "热词一", "count": 3},
            {"query": "半月前的词", "count": 2},
        ]

    def test_hot_queries_limit(self, client, user_a, auth_a):
        uid = user_a["user"]["id"]
        _add_events(uid, [
            ("search", _now_iso(), {"query": f"词{i}"}) for i in range(6)
        ])
        assert len(client.get("/api/stats/hot-queries?limit=3", headers=auth_a).json()["items"]) == 3
        assert len(client.get("/api/stats/hot-queries?limit=10", headers=auth_a).json()["items"]) == 6

    def test_hot_queries_validation(self, client, user_a, auth_a):
        assert client.get("/api/stats/hot-queries?limit=0", headers=auth_a).status_code == 400
        assert client.get("/api/stats/hot-queries?limit=11", headers=auth_a).status_code == 400
        assert client.get("/api/stats/hot-queries?days=14", headers=auth_a).status_code == 400
        assert client.get("/api/stats/hot-queries").status_code == 401  # 需登录


class TestSharedWeekNew:
    def test_scope_shared_week_new(self, client, user_a, auth_a):
        r = client.post("/api/documents", json={"title": "今天贡献", "content": "c"}, headers=auth_a)
        assert client.post(f"/api/documents/{r.json()['id']}/contribute", headers=auth_a).status_code == 201

        from server.db.models import Contribution, Document as Doc, User
        from server.db.session import engine as _engine
        from sqlmodel import Session as _Session, select as _select
        with _Session(_engine) as s:  # 8 天前的旧贡献（北京窗口外）
            owner = s.get(User, user_a["user"]["id"])
            old = Doc(owner_id=owner.id, title="旧贡献", content="c", tags="[]")
            s.add(old)
            s.flush()
            s.add(Contribution(
                doc_id=old.id, owner_id=owner.id,
                shared_at=_iso(datetime.now(TZ_UTC) - timedelta(days=8)),
            ))
            s.commit()

        body = client.get("/api/documents?scope=shared", headers=auth_a).json()
        assert body["week_new"] == 1  # 仅今日那条
        assert body["total"] == 2

    def test_other_scopes_no_week_new(self, client, user_a, auth_a):
        r = client.post("/api/documents", json={"title": "私有", "content": "c"}, headers=auth_a)
        for scope in ("mine", "all"):
            body = client.get(f"/api/documents?scope={scope}", headers=auth_a).json()
            assert "week_new" not in body


class TestProjectGrowthFields:
    def test_project_week_new_and_updated_at(self, client, user_a, auth_a):
        pid = client.post("/api/projects", json={"name": "专项"}, headers=auth_a).json()["id"]
        detail = client.get(f"/api/projects/{pid}", headers=auth_a).json()
        assert detail["week_new"] == 0
        assert detail["updated_at"] == detail["created_at"]  # 无分享回退 created_at

        r = client.post("/api/documents", json={"title": "P 文档", "content": "c"}, headers=auth_a)
        assert (
            client.post(f"/api/documents/{r.json()['id']}/shares", json={"project_id": pid}, headers=auth_a).status_code
            == 201
        )
        listed = client.get("/api/projects", headers=auth_a).json()["items"][0]
        detail = client.get(f"/api/projects/{pid}", headers=auth_a).json()
        assert listed["week_new"] == 1 and detail["week_new"] == 1
        assert listed["updated_at"] == detail["updated_at"]
        assert listed["updated_at"] > listed["created_at"]  # max(shared_at) 已越过创建时间

    def test_project_documents_shared_by_name(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = client.post("/api/projects", json={"name": "协作"}, headers=auth_a).json()["id"]
        client.post(f"/api/projects/{pid}/members", json={"usernames": ["bob"]}, headers=auth_a)
        r = client.post("/api/documents", json={"title": "B 的分享", "content": "c"}, headers=auth_b)
        assert (
            client.post(f"/api/documents/{r.json()['id']}/shares", json={"project_id": pid}, headers=auth_b).status_code
            == 201
        )
        items = client.get(f"/api/projects/{pid}/documents", headers=auth_a).json()["items"]
        assert len(items) == 1
        assert items[0]["shared_by_name"] == "Bob"
        assert items[0]["owner_name"] == "Bob"
        assert items[0]["owner_post"] is None  # B 未填岗位


class TestOwnerPost:
    def test_doc_out_owner_post(self, client, register, user_a, auth_a, user_b, auth_b):
        client.put("/api/me", json={"post": "前端工程师"}, headers=auth_a)
        doc = client.post(
            "/api/documents", json={"title": "岗位文档", "content": "c"}, headers=auth_a
        ).json()
        assert doc["owner_post"] == "前端工程师"  # 详情（doc_out）

        doc_b = client.post(
            "/api/documents", json={"title": "B 无岗位", "content": "c"}, headers=auth_b
        ).json()
        assert doc_b["owner_post"] is None

        items = client.get("/api/documents?scope=mine", headers=auth_a).json()["items"]
        assert items[0]["id"] == doc["id"]
        assert items[0]["owner_post"] == "前端工程师"
        items_b = client.get("/api/documents?scope=mine", headers=auth_b).json()["items"]
        assert items_b[0]["id"] == doc_b["id"]
        assert items_b[0]["owner_post"] is None
