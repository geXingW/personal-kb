"""用户搜索（仅本系统注册用户、字段白名单）与 PUT /api/me 岗位维护测试。"""
from sqlmodel import Session, select

from server.db.models import User
from server.db.session import engine


def _register_many(register, specs):
    out = []
    for username, display_name in specs:
        out.append(register(username, display_name=display_name))
    return out


class TestUsersSearch:
    def test_username_fuzzy_nocase(self, client, register, user_a, auth_a):
        _register_many(register, [("emp1001", "张伟"), ("emp1002", "李娜"), ("manager1", "王大力")])
        r = client.get("/api/users/search", params={"keyword": "emp"}, headers=auth_a)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == 2
        assert [i["username"] for i in body["items"]] == ["emp1001", "emp1002"]  # 按用户名排序
        r = client.get("/api/users/search", params={"keyword": "EMP10"}, headers=auth_a)
        assert r.json()["total"] == 2  # NOCASE：大小写不敏感

    def test_display_name_fuzzy(self, client, register, user_a, auth_a):
        _register_many(register, [("emp1001", "张伟"), ("emp1002", "李娜")])
        r = client.get("/api/users/search", params={"keyword": "张"}, headers=auth_a)
        body = r.json()
        assert body["total"] == 1
        assert body["items"][0]["username"] == "emp1001"
        assert body["items"][0]["display_name"] == "张伟"

    def test_field_whitelist(self, client, register, user_a, auth_a):
        register("emp1001", display_name="张伟")
        body = client.get("/api/users/search", params={"keyword": "emp1001"}, headers=auth_a).json()
        assert body["total"] == 1
        assert set(body["items"][0].keys()) == {"username", "display_name", "post"}
        assert body["items"][0]["post"] == ""  # 未填岗位 → 空串
        assert set(body.keys()) == {"items", "total"}

    def test_empty_keyword_returns_empty(self, client, user_a, auth_a):
        assert client.get("/api/users/search", params={"keyword": ""}, headers=auth_a).json() == {
            "items": [], "total": 0,
        }
        assert client.get("/api/users/search", params={"keyword": "   "}, headers=auth_a).json() == {
            "items": [], "total": 0,
        }
        # 缺省 keyword 同样返回空集
        assert client.get("/api/users/search", headers=auth_a).json() == {"items": [], "total": 0}

    def test_disabled_excluded(self, client, register, user_a, auth_a):
        register("emp1001", display_name="张伟")
        with Session(engine) as session:
            user = session.exec(select(User).where(User.username == "emp1001")).one()
            user.disabled_at = "2026-11-21T00:00:00.000Z"
            session.add(user)
            session.commit()
        body = client.get("/api/users/search", params={"keyword": "emp"}, headers=auth_a).json()
        assert body["total"] == 0

    def test_searcher_also_matched(self, client, user_a, auth_a):
        body = client.get("/api/users/search", params={"keyword": "ali"}, headers=auth_a).json()
        assert body["total"] == 1  # 搜索者本人（alice）也是注册用户，可被搜到
        assert body["items"][0]["username"] == "alice"

    def test_limit(self, client, register, user_a, auth_a):
        _register_many(register, [(f"emp{i:03d}", f"员工{i}") for i in range(3)])
        body = client.get("/api/users/search", params={"keyword": "emp", "limit": 1}, headers=auth_a).json()
        assert body["total"] == 3 and len(body["items"]) == 1
        # limit 上限 50
        assert client.get("/api/users/search", params={"keyword": "emp", "limit": 51}, headers=auth_a).status_code == 400
        assert client.get("/api/users/search", params={"keyword": "emp", "limit": 50}, headers=auth_a).status_code == 200

    def test_like_chars_escaped(self, client, register, user_a, auth_a):
        register("emp1001", display_name="张伟")
        body = client.get("/api/users/search", params={"keyword": "emp%"}, headers=auth_a).json()
        assert body["total"] == 0  # % 不作通配符

    def test_requires_auth(self, client):
        assert client.get("/api/users/search", params={"keyword": "x"}).status_code == 401


class TestUpdateMe:
    def test_put_post_roundtrip(self, client, user_a, auth_a):
        r = client.put("/api/me", json={"post": "项目经理"}, headers=auth_a)
        assert r.status_code == 200, r.text
        body = r.json()
        # 与 GET /api/me 同构
        assert body == client.get("/api/me", headers=auth_a).json()
        assert set(body.keys()) == {"id", "username", "display_name", "role", "post", "created_at"}
        assert body["post"] == "项目经理"
        # 搜索能带出岗位
        found = client.get("/api/users/search", params={"keyword": "ali"}, headers=auth_a).json()
        assert found["items"][0]["post"] == "项目经理"

    def test_post_stripped_and_cleared(self, client, user_a, auth_a):
        r = client.put("/api/me", json={"post": "  前端工程师  "}, headers=auth_a)
        assert r.json()["post"] == "前端工程师"
        r = client.put("/api/me", json={"post": ""}, headers=auth_a)  # 空串清空
        assert r.status_code == 200
        assert r.json()["post"] == ""
        with Session(engine) as session:  # 清空后库内为 NULL
            user = session.exec(select(User).where(User.username == "alice")).one()
            assert user.post is None

    def test_post_validation(self, client, user_a, auth_a):
        assert client.put("/api/me", json={"post": "长" * 65}, headers=auth_a).status_code == 400
        assert client.put("/api/me", json={}, headers=auth_a).status_code == 400  # post 必填

    def test_put_me_requires_auth(self, client):
        assert client.put("/api/me", json={"post": "x"}).status_code == 401
