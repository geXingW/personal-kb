"""点赞域测试：赞/取消幂等、可见性 404、like_count / liked_by_me 口径、事件埋点。"""


def _create(client, headers, title="点赞文档", content="正文内容"):
    r = client.post(
        "/api/documents",
        json={"title": title, "content": content, "tags": []},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _like(client, headers, doc_id):
    return client.post(f"/api/documents/{doc_id}/like", headers=headers)


def _unlike(client, headers, doc_id):
    return client.delete(f"/api/documents/{doc_id}/like", headers=headers)


class TestLikeFlow:
    def test_like_and_unlike(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        r = _like(client, auth_a, doc["id"])
        assert r.status_code == 200
        assert r.json() == {"liked": True, "like_count": 1}
        r = _unlike(client, auth_a, doc["id"])
        assert r.status_code == 200
        assert r.json() == {"liked": False, "like_count": 0}

    def test_like_idempotent(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        assert _like(client, auth_a, doc["id"]).json() == {"liked": True, "like_count": 1}
        r = _like(client, auth_a, doc["id"])  # 重复赞幂等
        assert r.json() == {"liked": True, "like_count": 1}

    def test_unlike_idempotent(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        r = _unlike(client, auth_a, doc["id"])  # 未赞过直接取消
        assert r.status_code == 200
        assert r.json() == {"liked": False, "like_count": 0}

    def test_like_count_aggregates_users(self, client, register, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a)
        # bob 通过贡献可见后点赞
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        assert _like(client, auth_b, doc["id"]).json() == {"liked": True, "like_count": 1}
        assert _like(client, auth_a, doc["id"]).json() == {"liked": True, "like_count": 2}
        assert _unlike(client, auth_b, doc["id"]).json() == {"liked": False, "like_count": 1}

    def test_like_invisible_doc_404(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a)  # alice 私有
        r = _like(client, auth_b, doc["id"])
        assert r.status_code == 404
        assert r.json()["detail"]["code"] == "not_found"
        r = _unlike(client, auth_b, doc["id"])
        assert r.status_code == 404

    def test_like_requires_auth(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        assert client.post(f"/api/documents/{doc['id']}/like").status_code == 401
        assert client.delete(f"/api/documents/{doc['id']}/like").status_code == 401


class TestLikeFieldsInDocOut:
    def test_detail_fields(self, client, user_a, auth_a):
        doc = _create(client, auth_a)
        body = client.get(f"/api/documents/{doc['id']}", headers=auth_a).json()
        assert body["like_count"] == 0
        assert body["liked_by_me"] is False
        _like(client, auth_a, doc["id"])
        body = client.get(f"/api/documents/{doc['id']}", headers=auth_a).json()
        assert body["like_count"] == 1
        assert body["liked_by_me"] is True

    def test_liked_by_me_is_per_viewer(self, client, user_a, auth_a, user_b, auth_b):
        doc = _create(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a)
        _like(client, auth_b, doc["id"])
        # bob 视角：已赞
        shared = client.get("/api/documents?scope=shared", headers=auth_b).json()
        assert shared["total"] == 1
        assert shared["items"][0]["liked_by_me"] is True
        assert shared["items"][0]["like_count"] == 1
        # alice 视角：未赞但计数为 1
        mine = client.get("/api/documents?scope=mine", headers=auth_a).json()
        assert mine["items"][0]["liked_by_me"] is False
        assert mine["items"][0]["like_count"] == 1

    def test_member_can_like_project_shared_doc(self, client, user_a, auth_a, user_b, auth_b):
        r = client.post("/api/projects", json={"name": "点赞项目"}, headers=auth_a)
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        client.post(f"/api/projects/{pid}/members", json={"usernames": ["bob"]}, headers=auth_a)
        doc = _create(client, auth_a)
        client.post(f"/api/documents/{doc['id']}/shares", json={"project_id": pid}, headers=auth_a)
        assert _like(client, auth_b, doc["id"]).json() == {"liked": True, "like_count": 1}
        # 项目文档列表同样带点赞口径
        items = client.get(f"/api/projects/{pid}/documents", headers=auth_b).json()["items"]
        assert items[0]["liked_by_me"] is True and items[0]["like_count"] == 1


class TestLikeEvents:
    def test_events_logged_once(self, client, user_a, auth_a, read_events):
        doc = _create(client, auth_a)
        _like(client, auth_a, doc["id"])
        _like(client, auth_a, doc["id"])  # 幂等重复不再记
        _unlike(client, auth_a, doc["id"])
        _unlike(client, auth_a, doc["id"])  # 幂等重复不再记
        events = [e for e in read_events() if e["type"] in ("like", "unlike")]
        assert [e["type"] for e in events] == ["like", "unlike"]
        assert all(e["doc_id"] == doc["id"] for e in events)
        assert all(e["user_id"] == user_a["user"]["id"] for e in events)
