"""项目协作域测试：项目 CRUD、成员管理、项目文档列表、文档分享与可见性扩展。

可见性谓词（owner ∨ Contribution ∨ DocShare 到所在项目）在 fetch_visible_doc、
列表 scope=all、检索 _keep 三处同步，此处按成员/非成员/撤回分享三态覆盖。
"""
from server.db.session import get_connection


def _auth(register, username, display_name=None):
    r = register(username, display_name=display_name)
    return r, {"Authorization": f"Bearer {r['token']}"}


def _create_project(client, headers, name="测试项目", description=None):
    body = {"name": name}
    if description is not None:
        body["description"] = description
    r = client.post("/api/projects", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _add_members(client, headers, project_id, usernames):
    r = client.post(
        f"/api/projects/{project_id}/members", json={"usernames": usernames}, headers=headers
    )
    assert r.status_code == 200, r.text
    return r.json()


def _create_doc(client, headers, title="项目文档", content="正文内容"):
    r = client.post(
        "/api/documents",
        json={"title": title, "content": content, "tags": []},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _db_count(sql, params=()):
    conn = get_connection()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


class TestProjectCrud:
    def test_create_project(self, client, register, user_a, auth_a):
        item = _create_project(client, auth_a, name="知识沉淀", description="团队协作")
        assert set(item.keys()) == {
            "id", "name", "description", "owner_id", "owner_name",
            "is_owner", "member_count", "doc_count", "week_new", "updated_at", "created_at",
        }
        assert item["name"] == "知识沉淀"
        assert item["owner_id"] == user_a["user"]["id"]
        assert item["owner_name"] == "Alice"
        assert item["is_owner"] is True
        assert item["member_count"] == 1  # owner 自动是首个成员
        assert item["doc_count"] == 0
        assert item["created_at"]

    def test_create_project_owner_is_first_member(self, client, user_a, auth_a):
        pid = _create_project(client, auth_a)["id"]
        detail = client.get(f"/api/projects/{pid}", headers=auth_a).json()
        assert [m["user_id"] for m in detail["members"]] == [user_a["user"]["id"]]
        assert detail["members"][0]["is_owner"] is True

    def test_create_validation(self, client, auth_a):
        assert client.post("/api/projects", json={"name": "  "}, headers=auth_a).status_code == 400
        assert client.post("/api/projects", json={"name": "长" * 65}, headers=auth_a).status_code == 400
        assert client.post("/api/projects", json={"name": "x", "description": "d" * 501}, headers=auth_a).status_code == 400
        assert client.post("/api/projects", json={}, headers=auth_a).status_code == 400  # name 必填
        assert client.post("/api/projects", json={"name": "长" * 64}, headers=auth_a).status_code == 201
        assert client.post("/api/projects", json={"name": "x", "description": "长" * 500}, headers=auth_a).status_code == 201

    def test_list_created_and_joined(self, client, register, user_a, auth_a, user_b, auth_b):
        p1 = _create_project(client, auth_a, name="A 的项目")
        _create_project(client, auth_b, name="B 的项目")
        _add_members(client, auth_a, p1["id"], ["bob"])
        r = client.get("/api/projects", headers=auth_b).json()
        assert r["total"] == 2  # 我创建（B 的项目）+ 我加入（A 的项目）
        names = {p["name"] for p in r["items"]}
        assert names == {"A 的项目", "B 的项目"}
        by_name = {p["name"]: p for p in r["items"]}
        assert by_name["B 的项目"]["is_owner"] is True
        assert by_name["A 的项目"]["is_owner"] is False
        assert by_name["A 的项目"]["member_count"] == 2

    def test_list_order_created_desc(self, client, user_a, auth_a):
        _create_project(client, auth_a, name="第一个")
        _create_project(client, auth_a, name="第二个")
        items = client.get("/api/projects", headers=auth_a).json()["items"]
        assert [p["name"] for p in items] == ["第二个", "第一个"]  # created_at 倒序

    def test_detail_members_joined_order(self, client, register, user_a, auth_a, user_b, auth_b):
        carol, auth_carol = _auth(register, "carol", "Carol")
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob", "carol"])
        detail = client.get(f"/api/projects/{pid}", headers=auth_a).json()
        assert set(detail.keys()) == {
            "id", "name", "description", "owner_id", "owner_name", "is_owner",
            "created_at", "doc_count", "week_new", "updated_at", "members",
        }
        members = detail["members"]
        assert [m["user_id"] for m in members] == [
            user_a["user"]["id"], user_b["user"]["id"], carol["user"]["id"],
        ]  # joined_at 正序：owner 最先
        assert members[0]["username"] == "alice" and members[0]["is_owner"] is True
        assert members[1]["is_owner"] is False
        assert set(members[0].keys()) == {
            "user_id", "username", "display_name", "post", "is_owner", "joined_at",
        }
        assert members[0]["display_name"] == "Alice"
        assert members[0]["post"] == ""  # 未填岗位输出空串

    def test_detail_non_member_404(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        r = client.get(f"/api/projects/{pid}", headers=auth_b)
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "project_not_found"
        assert client.get("/api/projects/99999", headers=auth_a).status_code == 404

    def test_update_owner_only(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a, name="旧名", description="旧描述")["id"]
        _add_members(client, auth_a, pid, ["bob"])
        r = client.put(
            f"/api/projects/{pid}", json={"name": "新名", "description": "新描述"}, headers=auth_a
        )
        assert r.status_code == 200
        assert r.json()["name"] == "新名" and r.json()["description"] == "新描述"
        assert r.json()["member_count"] == 2
        # 成员非 owner → 403
        r = client.put(f"/api/projects/{pid}", json={"name": "篡改"}, headers=auth_b)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "not_project_owner"
        # 非成员 → 404（不泄露存在性）
        carol, auth_carol = _auth(register, "carol", "Carol")
        assert client.put(f"/api/projects/{pid}", json={"name": "x"}, headers=auth_carol).status_code == 404
        assert client.put("/api/projects/99999", json={"name": "x"}, headers=auth_a).status_code == 404

    def test_dissolve_cascades_but_keeps_docs(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a)
        r = client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a
        )
        assert r.status_code == 201
        r = client.delete(f"/api/projects/{pid}", headers=auth_a)
        assert r.status_code == 204
        assert client.get(f"/api/projects/{pid}", headers=auth_a).status_code == 404
        # 级联清理成员与分享，文档保留
        assert _db_count("SELECT COUNT(*) FROM project_members WHERE project_id = ?", (pid,)) == 0
        assert _db_count("SELECT COUNT(*) FROM doc_shares WHERE project_id = ?", (pid,)) == 0
        assert _db_count("SELECT COUNT(*) FROM documents WHERE id = ?", (doc["id"],)) == 1
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_a).status_code == 200

    def test_dissolve_owner_only(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        r = client.delete(f"/api/projects/{pid}", headers=auth_b)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "not_project_owner"
        carol, auth_carol = _auth(register, "carol", "Carol")
        assert client.delete(f"/api/projects/{pid}", headers=auth_carol).status_code == 404

    def test_project_events(self, client, user_a, auth_a, read_events):
        pid = _create_project(client, auth_a, name="事件项目")["id"]
        client.delete(f"/api/projects/{pid}", headers=auth_a)
        types = [e["type"] for e in read_events() if e["type"].startswith("project")]
        assert types == ["project_create", "project_dissolve"]
        create_ev = read_events("project_create")[0]
        assert create_ev["user_id"] == user_a["user"]["id"]


class TestMembers:
    def test_add_members_idempotent_and_skip_owner(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        assert _add_members(client, auth_a, pid, ["bob"]) == {"added": 1}
        assert _add_members(client, auth_a, pid, ["bob"]) == {"added": 0}  # 重复拉人幂等
        assert _add_members(client, auth_a, pid, ["alice"]) == {"added": 0}  # 用户名=owner 跳过
        assert _add_members(client, auth_a, pid, ["BOB"]) == {"added": 0}  # NOCASE 去重
        detail = client.get(f"/api/projects/{pid}", headers=auth_a).json()
        assert len(detail["members"]) == 2

    def test_add_members_unknown_username_all_or_nothing(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        r = client.post(
            f"/api/projects/{pid}/members",
            json={"usernames": ["bob", "nobody"]},
            headers=auth_a,
        )
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "user_not_found"
        assert _db_count("SELECT COUNT(*) FROM project_members WHERE project_id = ?", (pid,)) == 1  # 仅 owner，bob 未加入

    def test_add_members_owner_only(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        carol, auth_carol = _auth(register, "carol", "Carol")
        r = client.post(
            f"/api/projects/{pid}/members", json={"usernames": ["carol"]}, headers=auth_b
        )
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "not_project_owner"
        assert client.post(
            f"/api/projects/{pid}/members", json={"usernames": ["carol"]}, headers=auth_carol
        ).status_code == 404  # 非成员不泄露存在性

    def test_member_quit(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        assert client.delete(f"/api/projects/{pid}/members/me", headers=auth_b).status_code == 204
        assert client.get(f"/api/projects/{pid}", headers=auth_b).status_code == 404  # 退出后不可见
        detail = client.get(f"/api/projects/{pid}", headers=auth_a).json()
        assert len(detail["members"]) == 1
        # 再退一次 → 404（已非成员）
        assert client.delete(f"/api/projects/{pid}/members/me", headers=auth_b).status_code == 404

    def test_owner_cannot_quit(self, client, user_a, auth_a):
        pid = _create_project(client, auth_a)["id"]
        r = client.delete(f"/api/projects/{pid}/members/me", headers=auth_a)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "owner_quit_forbidden"

    def test_remove_member_by_owner(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        r = client.delete(f"/api/projects/{pid}/members/{user_b['user']['id']}", headers=auth_a)
        assert r.status_code == 204
        assert client.get(f"/api/projects/{pid}", headers=auth_b).status_code == 404
        # 移除非成员 → 404
        assert client.delete(
            f"/api/projects/{pid}/members/{user_b['user']['id']}", headers=auth_a
        ).status_code == 404

    def test_remove_owner_self_forbidden(self, client, user_a, auth_a):
        pid = _create_project(client, auth_a)["id"]
        r = client.delete(f"/api/projects/{pid}/members/{user_a['user']['id']}", headers=auth_a)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "owner_quit_forbidden"

    def test_remove_member_owner_only(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        carol, auth_carol = _auth(register, "carol", "Carol")
        _add_members(client, auth_a, pid, ["carol"])
        r = client.delete(
            f"/api/projects/{pid}/members/{carol['user']['id']}", headers=auth_b
        )
        assert r.status_code == 403  # 成员非 owner
        assert client.delete(
            f"/api/projects/{pid}/members/{carol['user']['id']}", headers=auth_carol
        ).status_code == 403  # 普通成员同样不可移除他人

    def test_member_events(self, client, user_a, auth_a, user_b, auth_b, read_events):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        client.delete(f"/api/projects/{pid}/members/{user_b['user']['id']}", headers=auth_a)
        types = [e["type"] for e in read_events() if e["type"].startswith("member_")]
        assert types == ["member_add", "member_remove"]


class TestProjectShares:
    def test_share_flow(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a)
        r = client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a
        )
        assert r.status_code == 201
        assert r.json() == {"doc_id": doc["id"], "project_id": pid}
        # 已分享幂等 → 200 同体
        r2 = client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a
        )
        assert r2.status_code == 200
        assert r2.json() == {"doc_id": doc["id"], "project_id": pid}

    def test_share_permission_matrix(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a)
        # alice 先分享，bob 才可见
        assert client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a
        ).status_code == 201
        # 文档可见但非文档 owner → 403 forbidden
        r = client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_b
        )
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "forbidden"
        # 他人私有文档（不可见）→ 404 not_found
        doc_b = _create_doc(client, auth_b, title="B 私有")
        assert client.post(
            f"/api/documents/{doc_b['id']}/shares", json={"project_id": pid}, headers=auth_a
        ).status_code == 404
        # 非本人所在项目 → 404 project_not_found
        assert client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": 99999}, headers=auth_a
        ).status_code == 404
        carol, auth_carol = _auth(register, "carol", "Carol")
        pid_carol = _create_project(client, auth_carol, name="Carol 的项目")["id"]
        assert client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid_carol}, headers=auth_a
        ).status_code == 404  # alice 不是该项目成员

    def test_unshare_flow(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        r = client.delete(f"/api/documents/{doc['id']}/shares/{pid}", headers=auth_a)
        assert r.status_code == 204
        # 未分享 → 404 not_shared
        r = client.delete(f"/api/documents/{doc['id']}/shares/{pid}", headers=auth_a)
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "not_shared"

    def test_unshare_by_project_owner(self, client, user_a, auth_a, user_b, auth_b):
        """项目 owner（非文档 owner）可撤销分享。"""
        pid = _create_project(client, auth_b, name="B 的项目")["id"]  # bob 是项目 owner
        _add_members(client, auth_b, pid, ["alice"])
        doc = _create_doc(client, auth_a)  # alice 的文档
        assert client.post(
            f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a
        ).status_code == 201
        r = client.delete(f"/api/documents/{doc['id']}/shares/{pid}", headers=auth_b)
        assert r.status_code == 204

    def test_unshare_permission(self, client, register, user_a, auth_a, user_b, auth_b):
        carol, auth_carol = _auth(register, "carol", "Carol")
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob", "carol"])
        doc = _create_doc(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        # 普通成员（既非文档 owner 也非项目 owner）→ 403
        r = client.delete(f"/api/documents/{doc['id']}/shares/{pid}", headers=auth_carol)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "forbidden"

    def test_share_events(self, client, user_a, auth_a, read_events):
        pid = _create_project(client, auth_a)["id"]
        doc = _create_doc(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        client.delete(f"/api/documents/{doc['id']}/shares/{pid}", headers=auth_a)
        events = [e for e in read_events() if e["type"] in ("doc_share", "doc_unshare")]
        assert [e["type"] for e in events] == ["doc_share", "doc_unshare"]
        assert all(e["doc_id"] == doc["id"] for e in events)


class TestProjectDocuments:
    def test_project_documents_list(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        d1 = _create_doc(client, auth_a, title="文档一")
        d2 = _create_doc(client, auth_a, title="文档二")
        client.post(f"/api/documents/{d1['id']}/shares", json={"project_id": pid}, headers=auth_a)
        client.post(f"/api/documents/{d2['id']}/shares", json={"project_id": pid}, headers=auth_a)
        r = client.get(f"/api/projects/{pid}/documents", headers=auth_b).json()
        assert r["total"] == 2
        assert {i["id"] for i in r["items"]} == {d1["id"], d2["id"]}
        # 条目与 /api/documents 同构（doc_out 全字段）
        item = r["items"][0]
        for key in ("id", "title", "owner_name", "contributed", "like_count", "liked_by_me", "shared_projects"):
            assert key in item
        # 未分享的私有文档不在列表
        _create_doc(client, auth_a, title="未分享")
        assert client.get(f"/api/projects/{pid}/documents", headers=auth_a).json()["total"] == 2

    def test_project_documents_member_only(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        doc = _create_doc(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        assert client.get(f"/api/projects/{pid}/documents", headers=auth_a).status_code == 200
        assert client.get(f"/api/projects/{pid}/documents", headers=auth_b).status_code == 404
        carol, auth_carol = _auth(register, "carol", "Carol")
        assert client.get(f"/api/projects/{pid}/documents", headers=auth_carol).status_code == 404

    def test_documents_project_id_filter(self, client, register, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a, title="项目内文档")
        _create_doc(client, auth_a, title="项目外文档")
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        # 成员按 project_id 过滤 → 仅项目分享文档（scope 缺省不收缩为 mine）
        r = client.get(f"/api/documents?project_id={pid}", headers=auth_b).json()
        assert r["total"] == 1 and r["items"][0]["id"] == doc["id"]
        # owner 同样可见
        assert client.get(f"/api/documents?project_id={pid}", headers=auth_a).json()["total"] == 1
        # 非成员 → 404 project_not_found
        carol, auth_carol = _auth(register, "carol", "Carol")
        r = client.get(f"/api/documents?project_id={pid}", headers=auth_carol)
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "project_not_found"
        # 项目不存在 → 同 404
        assert client.get("/api/documents?project_id=99999", headers=auth_a).status_code == 404


class TestProjectShareVisibility:
    """可见性谓词扩展：owner ∨ Contribution ∨ DocShare 到所在项目（三处同步）。"""

    def test_member_sees_project_doc_everywhere(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a, title="项目共享", content="水母无线充电器项目资料")
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)

        # 详情可见
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_b).status_code == 200
        # 列表 scope=all 可见、mine/shared 不变语义
        assert client.get("/api/documents?scope=all", headers=auth_b).json()["total"] == 1
        assert client.get("/api/documents?scope=mine", headers=auth_b).json()["total"] == 0
        assert client.get("/api/documents?scope=shared", headers=auth_b).json()["total"] == 0
        # 检索 scope=all 命中、shared 不命中
        def _search(headers, scope):
            r = client.post(
                "/api/search", json={"query": "水母无线充电器", "scope": scope}, headers=headers
            )
            assert r.status_code == 200, r.text
            return r.json()["total"]

        assert _search(auth_b, "all") == 1
        assert _search(auth_b, "shared") == 0

    def test_non_member_cannot_see(self, client, register, user_a, auth_a, user_b, auth_b):
        carol, auth_carol = _auth(register, "carol", "Carol")
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a, title="项目内", content="海星破壁机独占词内容")
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_carol).status_code == 404
        assert client.get("/api/documents?scope=all", headers=auth_carol).json()["total"] == 0
        r = client.post("/api/search", json={"query": "海星破壁机", "scope": "all"}, headers=auth_carol)
        assert r.json()["total"] == 0

    def test_unshare_revokes_visibility(self, client, user_a, auth_a, user_b, auth_b):
        pid = _create_project(client, auth_a)["id"]
        _add_members(client, auth_a, pid, ["bob"])
        doc = _create_doc(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_b).status_code == 200
        client.delete(f"/api/documents/{doc['id']}/shares/{pid}", headers=auth_a)
        assert client.get(f"/api/documents/{doc['id']}", headers=auth_b).status_code == 404
        assert client.get("/api/documents?scope=all", headers=auth_b).json()["total"] == 0
        # owner 视角不受影响，shared_projects 计算列同步收回
        body = client.get(f"/api/documents/{doc['id']}", headers=auth_a).json()
        assert body["shared_projects"] == []

    def test_shared_projects_field(self, client, user_a, auth_a):
        p1 = _create_project(client, auth_a, name="项目甲")
        p2 = _create_project(client, auth_a, name="项目乙")
        doc = _create_doc(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": p1["id"]}, headers=auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": p2["id"]}, headers=auth_a)
        body = client.get(f"/api/documents/{doc['id']}", headers=auth_a).json()
        got = {(p["id"], p["name"]) for p in body["shared_projects"]}
        assert got == {(p1["id"], "项目甲"), (p2["id"], "项目乙")}
