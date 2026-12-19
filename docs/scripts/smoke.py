"""真实进程冒烟测试：uvicorn 起服后运行。

用法：python docs/scripts/smoke.py [base_url]   # 默认 http://127.0.0.1:8321
前置：先运行 docs/scripts/seed.py 预置演示账号（注册接口已下线）。
覆盖：health / 演示账号登录 / 建文档 / 密钥创建 / API Key 通道访问 REST / OpenAPI。
"""
import sys

import httpx


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8321"
    c = httpx.Client(base_url=base, timeout=10)

    r = c.get("/api/health")
    assert r.status_code == 200, r.text
    print("health OK:", r.json())

    r = c.post("/api/auth/demo/login")
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    print("demo login OK, user =", r.json()["user"]["username"])

    hdr = {"Authorization": f"Bearer {token}"}
    r = c.post(
        "/api/documents",
        json={"title": "冒烟测试文档", "content": "SQLite WAL 写入测试", "tags": ["smoke"]},
        headers=hdr,
    )
    assert r.status_code == 201, r.text
    print("create doc OK, id =", r.json()["id"])

    r = c.post("/api/keys", json={"name": "Smoke Key"}, headers=hdr)
    assert r.status_code == 201, r.text
    key = r.json()["key"]
    print("create key OK, prefix =", r.json()["key_prefix"])

    r = c.get("/api/documents?scope=mine", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200 and r.json()["total"] == 1, r.text
    print("list via API Key channel OK:", r.json()["items"][0]["title"])

    r = c.get("/openapi.json")
    assert r.status_code == 200, r.text
    print("openapi OK, paths =", len(r.json()["paths"]))

    print("SMOKE PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
