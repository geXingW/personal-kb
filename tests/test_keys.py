"""API Key 创建 / 列表 / 吊销 / 双通道认证测试。"""


def _create_key(client, headers, name="Claude Desktop"):
    r = client.post("/api/keys", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


class TestKeyManagement:
    def test_create_returns_plaintext_once(self, client, user_a, auth_a):
        data = _create_key(client, auth_a)
        plaintext = data["key"]
        assert plaintext.startswith("kb_sk_")
        assert len(plaintext) == 49  # kb_sk_ + token_urlsafe(32) 43 字符
        assert data["key_prefix"] == plaintext[:12]
        assert data["name"] == "Claude Desktop"
        assert data["revoked_at"] is None

        # 列表只回 prefix 与状态，永不回明文/哈希
        r = client.get("/api/keys", headers=auth_a)
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 1
        assert "key" not in items[0]
        assert items[0]["key_prefix"] == plaintext[:12]

    def test_create_requires_name(self, client, user_a, auth_a):
        r = client.post("/api/keys", json={}, headers=auth_a)
        assert r.status_code == 400  # 统一 400（§8.3），非 FastAPI 默认 422

    def test_list_isolated_per_user(self, client, user_a, auth_a, user_b, auth_b):
        _create_key(client, auth_a, name="A 的密钥")
        r = client.get("/api/keys", headers=auth_b)
        assert r.json()["items"] == []

    def test_keys_require_auth(self, client):
        assert client.get("/api/keys").status_code == 401


class TestKeyAuthChannel:
    def test_api_key_authenticates_rest(self, client, user_a, auth_a):
        """双通道：API Key 在 REST 上同样解析为 user_id。"""
        key = _create_key(client, auth_a)["key"]
        r = client.get("/api/me", headers={"Authorization": f"Bearer {key}"})
        assert r.status_code == 200
        assert r.json()["username"] == "alice"

    def test_last_used_at_updated(self, client, user_a, auth_a):
        key = _create_key(client, auth_a)["key"]
        assert client.get("/api/me", headers={"Authorization": f"Bearer {key}"}).status_code == 200
        items = client.get("/api/keys", headers=auth_a).json()["items"]
        assert items[0]["last_used_at"] is not None

    def test_create_key_using_key(self, client, user_a, auth_a):
        """用密钥认证再创建密钥（链式验证双通道对全部端点生效）。"""
        key = _create_key(client, auth_a)["key"]
        r = client.post("/api/keys", json={"name": "第二个"}, headers={"Authorization": f"Bearer {key}"})
        assert r.status_code == 201

    def test_invalid_key_rejected(self, client):
        r = client.get("/api/me", headers={"Authorization": "Bearer kb_sk_forged-key-value"})
        assert r.status_code == 401


class TestKeyRevoke:
    def test_revoke_takes_effect_immediately(self, client, user_a, auth_a):
        data = _create_key(client, auth_a)
        key, key_id = data["key"], data["id"]

        r = client.delete(f"/api/keys/{key_id}", headers=auth_a)
        assert r.status_code == 200
        assert r.json()["revoked_at"] is not None

        # 吊销即时生效
        assert client.get("/api/me", headers={"Authorization": f"Bearer {key}"}).status_code == 401

    def test_revoke_is_idempotent(self, client, user_a, auth_a):
        key_id = _create_key(client, auth_a)["id"]
        assert client.delete(f"/api/keys/{key_id}", headers=auth_a).status_code == 200
        assert client.delete(f"/api/keys/{key_id}", headers=auth_a).status_code == 200

    def test_cannot_revoke_others_key(self, client, user_a, auth_a, user_b, auth_b):
        """非本人的密钥视同不存在 → 404，且原密钥仍可用。"""
        data = _create_key(client, auth_a)
        r = client.delete(f"/api/keys/{data['id']}", headers=auth_b)
        assert r.status_code == 404
        r = client.get("/api/me", headers={"Authorization": f"Bearer {data['key']}"})
        assert r.status_code == 200

    def test_key_events_recorded(self, client, user_a, auth_a, read_events):
        key_id = _create_key(client, auth_a)["id"]
        client.delete(f"/api/keys/{key_id}", headers=auth_a)
        types = [e["type"] for e in read_events()]
        assert "key_create" in types and "key_revoke" in types
