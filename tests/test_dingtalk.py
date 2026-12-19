"""钉钉扫码登录测试。

换证三步链路（authCode → userAccessToken → unionId → userid）mock 掉，
验证工号匹配 / 自动建号 / 错误映射 / 事件埋点，以及 corp token 缓存。
"""
import json
import time

import pytest

from server.config import settings
from server.services import dingtalk as dt
from server.db.session import get_connection


def mock_resolve(monkeypatch, userid="80001234", name="张三"):
    monkeypatch.setattr(dt, "resolve_userid", lambda code: (userid, name))


def mock_resolve_raises(monkeypatch, exc):
    def _boom(code):
        raise exc

    monkeypatch.setattr(dt, "resolve_userid", _boom)


def _fake_json(body):
    def _fake(method, url, **kw):
        return body

    return _fake


def _login(client, code="one-time-code"):
    return client.post("/api/auth/dingtalk/login", json={"auth_code": code})


class TestConfig:
    def test_disabled_when_unconfigured(self, client, monkeypatch):
        # 默认不配置凭证：入口隐藏（enabled=false）、client_id 不外泄，登录端点 404
        monkeypatch.setattr(settings, "dingtalk_client_id", "")
        monkeypatch.setattr(settings, "dingtalk_client_secret", "")
        r = client.get("/api/auth/dingtalk/config")
        assert r.status_code == 200
        assert r.json() == {"enabled": False, "client_id": ""}
        login = _login(client)
        assert login.status_code == 404
        assert login.json()["detail"]["code"] == "dingtalk_disabled"

    def test_disabled_when_only_partially_configured(self, client, monkeypatch):
        # client_id 与 secret 缺一不可：只配一半同样视为未配置
        monkeypatch.setattr(settings, "dingtalk_client_id", "ding-test-key")
        monkeypatch.setattr(settings, "dingtalk_client_secret", "")
        assert client.get("/api/auth/dingtalk/config").json() == {"enabled": False, "client_id": ""}

    def test_enabled_when_configured(self, client, monkeypatch):
        # client_id 非机密（本就出现在跳转 URL 中），原样返回供前端拼授权链接；secret 不出现在响应里
        monkeypatch.setattr(settings, "dingtalk_client_id", "ding-test-key")
        monkeypatch.setattr(settings, "dingtalk_client_secret", "test-secret-not-real")
        r = client.get("/api/auth/dingtalk/config")
        assert r.status_code == 200
        assert r.json() == {"enabled": True, "client_id": "ding-test-key"}
        assert "test-secret-not-real" not in r.text


class TestLogin:
    @pytest.fixture(autouse=True)
    def _configured_dingtalk(self, monkeypatch):
        # 本类用例只关心换证之后的逻辑：给一对假凭证让通道处于「已配置」状态（换证本身被 mock，不发请求）
        monkeypatch.setattr(settings, "dingtalk_client_id", "ding-test-key")
        monkeypatch.setattr(settings, "dingtalk_client_secret", "test-secret-not-real")

    def test_match_existing_user(self, register, client, monkeypatch, read_events):
        mock_resolve(monkeypatch, userid="80001234")
        register("80001234")
        r = _login(client)
        assert r.status_code == 200
        data = r.json()
        assert data["user"]["username"] == "80001234"
        # 签发的 token 与密码通道完全同构
        me = client.get("/api/me", headers={"Authorization": f"Bearer {data['token']}"})
        assert me.status_code == 200
        assert me.json()["username"] == "80001234"
        events = read_events("login")
        assert len(events) == 1
        assert json.loads(events[0]["detail"])["via"] == "dingtalk"

    def test_match_case_insensitive(self, register, client, monkeypatch):
        # username 列 COLLATE NOCASE：工号大小写差异仍命中同一账号
        mock_resolve(monkeypatch, userid="ab0012")
        register("AB0012")
        r = _login(client)
        assert r.status_code == 200
        assert r.json()["user"]["username"] == "AB0012"

    def test_auto_create_member(self, register, client, monkeypatch, read_events):
        register("admin1")  # 先占住首用户，扫码建号才应是 member
        mock_resolve(monkeypatch, userid="90005678", name="李四")
        r = _login(client)
        assert r.status_code == 200
        data = r.json()
        assert data["user"]["username"] == "90005678"
        assert data["user"]["display_name"] == "李四"  # 显示名取钉钉姓名
        assert data["user"]["role"] == "member"
        events = read_events("register")  # 自动建号记 register（注册即登录语义）
        assert len(events) == 2  # admin1 的 register + 扫码建号的 register
        assert json.loads(events[1]["detail"]) == {"username": "90005678", "via": "dingtalk"}

    def test_first_scan_is_admin(self, client, monkeypatch):
        # A1 规则对扫码通道同样生效：空库首个扫码用户为管理员
        mock_resolve(monkeypatch, userid="90005678")
        r = _login(client)
        assert r.json()["user"]["role"] == "admin"

    def test_disabled_user_rejected(self, register, client, monkeypatch):
        mock_resolve(monkeypatch, userid="80001234")
        register("80001234")
        conn = get_connection()
        try:
            conn.execute("UPDATE users SET disabled_at = '2026-01-01T00:00:00.000Z'")
            conn.commit()
        finally:
            conn.close()
        r = _login(client)
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "user_disabled"

    def test_not_in_org(self, client, monkeypatch):
        mock_resolve_raises(monkeypatch, dt.NotInOrgError("该钉钉账号不在企业通讯录内"))
        r = _login(client)
        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "dingtalk_not_in_org"

    def test_upstream_error(self, client, monkeypatch):
        mock_resolve_raises(monkeypatch, dt.DingTalkError("HTTP 500: boom"))
        r = _login(client)
        assert r.status_code == 502
        assert r.json()["detail"]["code"] == "dingtalk_error"

    def test_blank_code_rejected(self, client):
        r = _login(client, code="   ")
        # 参数校验失败由 app.py 统一转 400（覆盖 FastAPI 默认 422）
        assert r.status_code == 400


class TestDingTalkModule:
    """dingtalk.py 单元：corp token 缓存与错误映射（不走 HTTP）。"""

    def test_corp_token_cached(self, monkeypatch):
        monkeypatch.setattr(dt, "_corp_cache", {"token": "", "expire_at": 0.0})
        calls = []

        def fake(method, url, **kw):
            calls.append(url)
            return {"errcode": 0, "access_token": "corp-token", "expires_in": 7200}

        monkeypatch.setattr(dt, "_request_json", fake)
        assert dt.get_corp_access_token() == "corp-token"
        assert dt.get_corp_access_token() == "corp-token"
        assert len(calls) == 1  # 第二次命中缓存，gettoken 只打了一次

    def test_corp_token_error(self, monkeypatch):
        monkeypatch.setattr(dt, "_corp_cache", {"token": "", "expire_at": 0.0})
        monkeypatch.setattr(
            dt, "_request_json", _fake_json({"errcode": 60104, "errmsg": "invalid appkey"})
        )
        with pytest.raises(dt.DingTalkError):
            dt.get_corp_access_token()

    @pytest.mark.parametrize(
        "body",
        [
            {"errcode": 60121, "errmsg": "no such user"},  # 显式查无
            {"errcode": 0, "result": {"userid": ""}},  # errcode 0 但 userid 为空
        ],
    )
    def test_userid_not_found_variants(self, monkeypatch, body):
        monkeypatch.setattr(dt, "_corp_cache", {"token": "t", "expire_at": time.time() + 9999})
        monkeypatch.setattr(dt, "_request_json", _fake_json(body))
        with pytest.raises(dt.NotInOrgError):
            dt.get_userid_by_unionid("union-x")
