"""演示账号登录 / 演示账号名册 / /me 测试（用户名密码注册与登录已下线）。"""

import json

import pytest
from sqlmodel import Session, select

from server.db.models import User
from server.db.session import engine
from server.services.demo_accounts import DEMO_USERNAMES

DEMO_LOGIN = "/api/auth/demo/login"
DEMO_ACCOUNTS = "/api/auth/demo/accounts"


def _login(client, username=None):
    """演示通道登录；username 为 None 时不带请求体（旧前端 / smoke 脚本的调用方式）。"""
    return client.post(DEMO_LOGIN, json=None if username is None else {"username": username})


def _patch_user(username, **fields):
    """直连测试库修改用户字段（岗位 / 禁用时间等 register 夹具不覆盖的列）。"""
    with Session(engine) as session:
        user = session.exec(select(User).where(User.username == username)).one()
        for key, value in fields.items():
            setattr(user, key, value)
        session.add(user)
        session.commit()


class TestDemoLogin:
    def test_demo_login_ok(self, register, client):
        register("zhangsan", display_name="张三")
        r = client.post(DEMO_LOGIN)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["token"]
        assert data["user"]["username"] == "zhangsan"
        assert data["user"]["display_name"] == "张三"

    def test_demo_login_not_initialized(self, client):
        r = client.post(DEMO_LOGIN)
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "demo_not_initialized"

    def test_default_account_missing_while_other_users_exist(self, register, client):
        # 库内有用户但默认演示账号未预置，同样视为未初始化：别的用户顶不上来
        register("alice")
        r = client.post(DEMO_LOGIN)
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "demo_not_initialized"

    @pytest.mark.parametrize("username", ["alice", "admin", "zhangsan2", "ZhangSan", "ZHANGSAN"])
    def test_demo_login_rejects_non_whitelisted_username(self, register, client, read_events, username):
        register("alice", display_name="Alice")  # 非演示用户，且是库内首个用户（admin）
        register("zhangsan")  # 默认演示账号已预置：拒绝与「未初始化」可区分
        r = _login(client, username)
        assert r.status_code == 400, r.text
        assert r.json()["detail"]["code"] == "demo_user_forbidden"
        # 没有给该用户签发 token：响应体不带 token，也未走到「埋点 + 签发」那一段
        assert "token" not in r.json()
        assert read_events("login") == []

    def test_demo_login_disabled_user(self, register, client):
        register("zhangsan")
        with Session(engine) as session:
            user = session.exec(select(User).where(User.username == "zhangsan")).one()
            user.disabled_at = "2026-11-21T00:00:00.000Z"
            session.add(user)
            session.commit()
        r = client.post(DEMO_LOGIN)
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "user_disabled"

    def test_switched_account_disabled(self, register, client):
        register("zhangsan")
        register("lisi")
        _patch_user("lisi", disabled_at="2026-11-21T00:00:00.000Z")
        r = _login(client, "lisi")
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "user_disabled"
        assert "token" not in r.json()

    def test_switched_account_not_initialized(self, register, client):
        # 所选演示账号在白名单内但未预置：报错，不悄悄回落到默认账号（否则登进去的身份与所选不符）
        register("zhangsan")
        r = _login(client, "lisi")
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "demo_not_initialized"
        assert "token" not in r.json()

    def test_demo_login_records_event(self, register, client, read_events):
        register("zhangsan")
        client.post(DEMO_LOGIN)
        events = read_events("login")
        assert len(events) == 1
        assert events[0]["user_id"] is not None


class TestDemoSwitchAccount:
    def test_switch_to_another_demo_account(self, register, client, read_events):
        register("zhangsan", display_name="张三")
        register("lisi", display_name="李四")
        _patch_user("lisi", post="前端工程师")
        r = _login(client, "lisi")
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["user"]["username"] == "lisi"
        assert data["user"]["display_name"] == "李四"
        me = client.get("/api/me", headers={"Authorization": f"Bearer {data['token']}"})
        assert me.status_code == 200, me.text
        assert me.json()["id"] == data["user"]["id"]
        assert me.json()["username"] == "lisi"
        assert me.json()["display_name"] == "李四"
        # 埋点不变：login，detail 含 username 与 via: demo
        events = read_events("login")
        assert len(events) == 1
        assert events[0]["user_id"] == data["user"]["id"]
        assert json.loads(events[0]["detail"]) == {"username": "lisi", "via": "demo"}

    def test_each_switched_account_gets_its_own_identity(self, register, client):
        for name in ("zhangsan", "lisi", "wangwu"):
            register(name)
        tokens = {}
        for name in ("zhangsan", "lisi", "wangwu"):
            r = _login(client, name)
            assert r.status_code == 200, r.text
            assert r.json()["user"]["username"] == name
            tokens[name] = r.json()["token"]
        assert len(set(tokens.values())) == len(tokens)
        for name, token in tokens.items():
            me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
            assert me.status_code == 200
            assert me.json()["username"] == name

    @pytest.mark.parametrize(
        "body",
        [None, {}, {"username": ""}, {"username": "   "}],
        ids=["no-body", "empty-object", "empty-username", "blank-username"],
    )
    def test_login_without_username_uses_default_account(self, register, client, body):
        # 多个演示账号并存时，不指定 username 必须落到默认账号 zhangsan，
        # 而不是「第一个建的」wangwu 或「唯一的管理员」
        register("wangwu")
        register("lisi")
        register("zhangsan")
        r = client.post(DEMO_LOGIN, json=body)
        assert r.status_code == 200, r.text
        assert r.json()["user"]["username"] == "zhangsan"
        assert r.json()["user"]["role"] == "member"


class TestDemoAccounts:
    def test_lists_only_whitelisted_existing_enabled_users(self, register, client):
        # 建号顺序故意打乱：输出顺序必须跟白名单走，而不是跟库里的插入顺序
        register("zhangsan", display_name="张三")
        register("wangwu", display_name="王五")
        register("alice", display_name="Alice")  # 非演示用户
        register("zhaoliu", display_name="赵六")  # 白名单内，稍后禁用
        register("lisi", display_name="李四")
        register("zhangsan2", display_name="张二")  # 名字相近但不在白名单
        _patch_user("zhangsan", post="项目经理")
        _patch_user("lisi", post="前端工程师")
        _patch_user("zhaoliu", disabled_at="2026-11-21T00:00:00.000Z")

        r = client.get(DEMO_ACCOUNTS)  # 不带任何凭证
        assert r.status_code == 200, r.text
        data = r.json()
        assert set(data) == {"default", "accounts"}
        assert data["default"] == "zhangsan"
        assert [a["username"] for a in data["accounts"]] == ["zhangsan", "lisi", "wangwu"]
        assert data["accounts"][0] == {
            "username": "zhangsan", "display_name": "张三", "post": "项目经理", "role": "admin",
        }
        assert data["accounts"][1] == {
            "username": "lisi", "display_name": "李四", "post": "前端工程师", "role": "member",
        }
        assert data["accounts"][2] == {
            "username": "wangwu", "display_name": "王五", "post": "", "role": "member",  # 未填岗位归一为空串
        }
        # 名单外 / 已禁用用户的用户名与姓名一个都不许出现在响应里
        for leaked in ("alice", "Alice", "zhaoliu", "赵六", "zhangsan2", "张二"):
            assert leaked not in r.text

    def test_lists_every_present_whitelisted_user_in_whitelist_order(self, register, client):
        # 白名单 6 个全部预置：顺序与 DEMO_USERNAMES 完全一致
        for name in reversed(DEMO_USERNAMES):
            register(name)
        data = client.get(DEMO_ACCOUNTS).json()
        assert [a["username"] for a in data["accounts"]] == list(DEMO_USERNAMES)

    def test_default_value(self, client):
        # 空库也返回默认值（前端据此选胶囊；账号不存在时自然不在列表里）
        assert client.get(DEMO_ACCOUNTS).json() == {"default": "zhangsan", "accounts": []}

    def test_default_account_disabled_still_reported_as_default(self, register, client):
        # default 如实反映配置；默认账号不可用时由前端退到第一个可用账号
        register("zhangsan")
        register("lisi")
        _patch_user("zhangsan", disabled_at="2026-11-21T00:00:00.000Z")
        data = client.get(DEMO_ACCOUNTS).json()
        assert data["default"] == "zhangsan"
        assert [a["username"] for a in data["accounts"]] == ["lisi"]

    def test_returned_username_can_log_in(self, register, client):
        # 库里存的是大小写变体（列 NOCASE 仍唯一）：名册回传白名单内的规范名，
        # 前端原样回传即可通过登录的白名单校验并命中该用户
        register("ZhangSan", display_name="张三")
        data = client.get(DEMO_ACCOUNTS).json()
        assert [a["username"] for a in data["accounts"]] == ["zhangsan"]
        r = _login(client, data["accounts"][0]["username"])
        assert r.status_code == 200, r.text
        assert r.json()["user"]["username"] == "ZhangSan"

    def test_only_non_demo_users(self, register, client):
        register("alice")
        register("bob")
        assert client.get(DEMO_ACCOUNTS).json() == {"default": "zhangsan", "accounts": []}


class TestMe:
    def test_me_with_jwt(self, user_a, client):
        r = client.get("/api/me", headers={"Authorization": f"Bearer {user_a['token']}"})
        assert r.status_code == 200
        assert r.json()["username"] == "alice"

    def test_me_without_token(self, client):
        assert client.get("/api/me").status_code == 401

    def test_me_with_garbage_token(self, client):
        r = client.get("/api/me", headers={"Authorization": "Bearer not-a-jwt"})
        assert r.status_code == 401

    def test_me_with_tampered_jwt(self, user_a, client):
        r = client.get("/api/me", headers={"Authorization": f"Bearer {user_a['token']}x"})
        assert r.status_code == 401
