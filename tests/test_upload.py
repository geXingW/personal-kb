"""文件上传端点测试：multipart → 解析 → 建档 → upload 事件；shared_at 输出。"""
from io import BytesIO

from docx import Document as Docx
from pypdf import PdfWriter


def _upload(client, headers, filename, content):
    return client.post(
        "/api/documents/upload",
        files={"file": (filename, content)},
        headers=headers,
    )


class TestUpload:
    def test_txt_success(self, client, user_a, auth_a, read_events):
        r = _upload(client, auth_a, "检索笔记.txt", "SQLite WAL 笔记正文".encode("utf-8"))
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["title"] == "检索笔记"  # 文件名去扩展名
        assert body["source"] == "upload"
        assert body["content_type"] == "text"
        assert body["tags"] == []
        assert body["content"] == "SQLite WAL 笔记正文"
        assert body["summary"] == "SQLite WAL 笔记正文"
        assert body["owner_name"] == "Alice"
        assert body["owner_id"] == user_a["user"]["id"]
        events = read_events("upload")
        assert len(events) == 1 and events[0]["doc_id"] == body["id"]
        assert events[0]["user_id"] == user_a["user"]["id"]

    def test_md_markdown_content_type(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "RAG方案.md", "# 标题\n\n- 要点".encode("utf-8"))
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["content_type"] == "markdown"
        assert body["content"] == "# 标题\n\n- 要点"

    def test_markdown_long_extension(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "笔记.markdown", "长扩展名".encode("utf-8"))
        assert r.status_code == 201 and r.json()["content_type"] == "markdown"

    def test_extension_case_insensitive(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "大写.TXT", "upper".encode("utf-8"))
        assert r.status_code == 201 and r.json()["content_type"] == "text"

    def test_gbk_fallback(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "gbk笔记.txt", "中文内容GBK编码".encode("gbk"))
        assert r.status_code == 201, r.text
        assert r.json()["content"] == "中文内容GBK编码"

    def test_filename_with_path_stripped_to_basename(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "C:\\fakepath\\带路径文档.md", "x".encode("utf-8"))
        assert r.status_code == 201, r.text
        assert r.json()["title"] == "带路径文档"

    def test_invalid_extension_400(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "恶意.exe", b"MZ\x90\x00")
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "invalid_file_type"

    def test_no_extension_400(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "无扩展名", b"text")
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "invalid_file_type"

    def test_too_large_413(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "超大.txt", b"x" * (10 * 1024 * 1024 + 1))
        assert r.status_code == 413
        assert r.json()["detail"]["code"] == "file_too_large"

    def test_blank_text_400(self, client, user_a, auth_a):
        r = _upload(client, auth_a, "空白.txt", b"  \n\t  ")
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "invalid_params"
        assert r.json()["detail"]["message"] == "未能从文件中抽取到文本内容"

    def test_blank_pdf_400(self, client, user_a, auth_a):
        """0 文本 pdf（仅空白页）→ 抽取为空 → 400。"""
        buf = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        writer.write(buf)
        r = _upload(client, auth_a, "空白页.pdf", buf.getvalue())
        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "invalid_params"

    def test_docx_success(self, client, user_a, auth_a):
        doc = Docx()
        doc.add_paragraph("第一段要点")
        doc.add_paragraph("第二段要点")
        buf = BytesIO()
        doc.save(buf)
        r = _upload(client, auth_a, "周报.docx", buf.getvalue())
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["content_type"] == "docx"
        lines = body["content"].split("\n")
        assert "第一段要点" in lines and "第二段要点" in lines

    def test_requires_auth(self, client):
        r = client.post("/api/documents/upload", files={"file": ("a.txt", b"x")})
        assert r.status_code == 401


class TestSharedAt:
    """文档输出新增 shared_at：无贡献为 None，贡献后为共享时间。"""

    def test_shared_at_none_then_set(self, client, user_a, auth_a, user_b, auth_b):
        doc = _upload(client, auth_a, "共享.md", "内容".encode("utf-8")).json()
        assert doc["shared_at"] is None

        mine = client.get("/api/documents?scope=mine", headers=auth_a).json()
        assert mine["items"][0]["shared_at"] is None

        assert client.post(f"/api/documents/{doc['id']}/contribute", headers=auth_a).status_code == 201
        mine = client.get("/api/documents?scope=mine", headers=auth_a).json()
        assert mine["items"][0]["shared_at"]  # 贡献后非空
        shared = client.get("/api/documents?scope=shared", headers=auth_b).json()
        assert shared["items"][0]["shared_at"]
        detail = client.get(f"/api/documents/{doc['id']}", headers=auth_b).json()
        assert detail["shared_at"]
