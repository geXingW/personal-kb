"""文本工具：Markdown / 纯文本正文拼装、去 Markdown 标记、纯文本摘要。"""
from __future__ import annotations

import re

_CN_NUM = "一二三四五六七八九十"
_CLOSERS = "”」』）)》"


def _lines(body) -> list[str]:
    if isinstance(body, str):
        return [ln.rstrip() for ln in body.strip().split("\n")]
    return [str(ln).rstrip() for ln in body]


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Markdown 表格行（作为某个小节的 body 行列表使用）。"""
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def md(title: str, intro: str, *sections: tuple[str, object]) -> str:
    """拼 Markdown：# 标题 + 引言 + 若干 ## 小节；小节 body 为字符串或行列表。"""
    parts = [f"# {title}", "", intro.strip(), ""]
    for head, body in sections:
        parts += [f"## {head}", "", "\n".join(_lines(body)).strip(), ""]
    return "\n".join(parts).rstrip() + "\n"


def plain(title: str, intro: str, *sections: tuple[str, object], numbered: bool = True) -> str:
    """pdf / docx / txt 上传解析后的纯文本形态（无 Markdown 标记的行式排版）。"""
    parts = [title.strip(), "", " ".join(_lines(intro)), ""]
    for i, (head, body) in enumerate(sections):
        parts.append(f"{_CN_NUM[i]}、{re.sub(r'^[一二三四五六七八九十、]+', '', head)}")
        for j, ln in enumerate(_lines(body), 1):
            ln = re.sub(r"^\s*(?:[-*+]\s+|\d+\.\s+)", "", ln).strip()
            if ln:
                parts.append(f"{j}. {ln}" if numbered else ln)
        parts.append("")
    return "\n".join(parts).rstrip() + "\n"


_MD_PATTERNS = [
    (re.compile(r"^#{1,6}\s*"), ""),
    (re.compile(r"^>\s?"), ""),
    (re.compile(r"^[-*+]\s+"), ""),
    (re.compile(r"^\d+\.\s+"), ""),
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)"), r"\1"),
    (re.compile(r"`([^`]+)`"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]+\)"), r"\1"),
]
_TABLE_SEP_RE = re.compile(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?")


def strip_markdown(text: str) -> str:
    """去掉 Markdown 标记（标题 / 列表 / 加粗 / 行内代码 / 表格 / 代码块），保留可读文字。"""
    out: list[str] = []
    in_code = False
    for raw in text.split("\n"):
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line:
            continue
        if _TABLE_SEP_RE.fullmatch(line):
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            line = "，".join(c for c in cells if c)
        for pat, rep in _MD_PATTERNS:
            line = pat.sub(rep, line)
        if line:
            out.append(line)
    return "\n".join(out)


_LIST_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+\.\s+|>\s?)")
_SEC_RE = re.compile(r"^[一二三四五六七八九十]+、")
_SENT_END = "。！？；"


def plain_text(content: str, title: str = "") -> str:
    """正文 → 去标记并压成单行的纯文本。

    列表项之间用「；」相接，标题后接「：」，表格只保留数据行；正文首行等于标题时跳过标题。
    """
    parts: list[str] = []
    in_code = False
    table_rows = 0
    for raw in content.split("\n"):
        line = raw.strip()
        if line.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not line:
            table_rows = 0
            continue
        if _TABLE_SEP_RE.fullmatch(line):
            continue
        if line.startswith("|"):
            table_rows += 1
            if table_rows == 1:  # 表头行
                continue
            text = "，".join(c.strip() for c in line.strip("|").split("|") if c.strip())
            if text:
                parts.append(text + "。")
            continue
        table_rows = 0
        is_item = bool(_LIST_RE.match(line))
        is_head = line.startswith("#") or bool(_SEC_RE.match(line))
        text = line
        for pat, rep in _MD_PATTERNS:
            text = pat.sub(rep, text)
        text = text.strip()
        if not text:
            continue
        if title and not parts and text == title.strip():
            continue
        if is_head:
            parts.append(text + "：")
        elif is_item:
            parts.append(text if text[-1] in _SENT_END else text + "；")
        else:
            parts.append(text if text[-1] in _SENT_END + "：…”" else text + "。")
    out = ""
    for p in parts:
        if out and re.search(r"[A-Za-z0-9_]$", out) and re.match(r"[A-Za-z0-9_]", p):
            out += " "
        out += p
    return re.sub(r"\s+", " ", out).strip()


def plain_summary(content: str, title: str = "", lo: int = 80, hi: int = 120) -> str:
    """纯文本摘要：去 Markdown 标记后取开头，尽量在句末标点处截断，长度落在 [lo, hi]。

    正文本身不足 lo 字时原样返回（自检会把它判为不达标）。
    """
    text = plain_text(content, title)
    if len(text) <= hi:
        return text
    window = text[:hi]
    cut = max(window.rfind(p) for p in "。！？；") + 1
    if cut < lo:
        cut = max(window.rfind(p) for p in "，,、：:") + 1
    if cut < lo:
        cut = hi
    while cut < len(window) and window[cut] in _CLOSERS:  # 句末标点后的右引号 / 右括号一并带上
        cut += 1
    return window[:cut].rstrip("，,、：: ")
