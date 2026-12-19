"""文本分块与切分原语（设计文档 §6）。

- chunk_text：markdown 先按行首标题（#/##/…）切段，段内超长再滑窗；
  纯文本直接滑窗；目标块长 350 字、重叠 50 字、单块硬上限 500 字；
- token_segments：CJK 相邻 2-gram + 拉丁小写词的切分原语，
  FTS5 bigram 预处理（server.services.search.bigramify）与 fake 嵌入词袋共用，
  保证关键词索引与 fake 向量看到同一套 token（测试里双路召回可对照）。
"""
import re

CHUNK_TARGET = 350
CHUNK_OVERLAP = 50
CHUNK_HARD_CAP = 500  # 单块硬上限（截断兜底，正常路径不会触达）

_HEADING_RE = re.compile(r"^#{1,6}(\s|$)")
# 句末标点（中英）与换行视为句子边界，切分时保留分隔符
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？；!?;\n])")
# CJK 统一表意文字（含扩展A）；拉丁/数字连串；其余（标点/空白/其他符号）为分隔符
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_WORD_RE = re.compile(r"[A-Za-z0-9]+")


def token_segments(text: str) -> list[str]:
    """CJK 连续段生成全部相邻 2-gram（孤字保留单字）；拉丁/数字连续段取整词小写。

    >>> token_segments("知识库RAG")
    ['知识', '识库', '库', 'rag']
    """
    out: list[str] = []
    for m in _CJK_RE.finditer(text):
        run = m.group(0)
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
    for m in _WORD_RE.finditer(text):
        out.append(m.group(0).lower())
    return out


def _windows(text: str, target: int, overlap: int) -> list[str]:
    """超长句子内部的固定字符滑窗（步长 target-overlap，天然携带重叠）。"""
    step = max(1, target - overlap)
    pieces: list[str] = []
    i = 0
    while i < len(text):
        pieces.append(text[i : i + target])
        if i + target >= len(text):
            break
        i += step
    return pieces


def _slide(text: str, target: int, overlap: int) -> list[str]:
    """句子感知滑窗：按句子装箱至 ~target，块间携带上一块尾部 ~overlap 字。"""
    if len(text) <= target:
        return [text]

    chunks: list[str] = []
    cur = ""
    for sent in _SENT_SPLIT_RE.split(text):
        if not sent:
            continue
        if len(sent) > target:  # 超长句：内部固定滑窗直出，先收尾当前块
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.extend(_windows(sent, target, overlap))
            continue
        if cur and len(cur) + len(sent) > target:  # 装不下 → 收块，携带尾部作重叠
            chunks.append(cur)
            cur = cur[-overlap:] if overlap > 0 else ""
            if len(cur) + len(sent) > target:  # 极端参数下重叠装不下则放弃重叠
                cur = ""
        cur += sent
    if cur:
        chunks.append(cur)
    return chunks


def _md_segments(content: str) -> list[str]:
    """markdown 按行首标题切段（标题行随段保留，段间不再做跨段重叠）。"""
    segments: list[str] = []
    current: list[str] = []
    for line in content.split("\n"):
        if _HEADING_RE.match(line):
            if any(l.strip() for l in current):
                segments.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if any(l.strip() for l in current):
        segments.append("\n".join(current))
    return segments


def chunk_text(
    content: str, content_type: str, target: int = CHUNK_TARGET, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    """正文分块（设计文档 §6）。空/纯空白内容返回 []。"""
    if not content or not content.strip():
        return []
    overlap = max(0, min(overlap, target - 1))

    if content_type == "markdown":
        segments = _md_segments(content)
    else:  # text / pdf / docx 等抽取文本一律按纯文本处理
        segments = [content]

    chunks: list[str] = []
    for seg in segments:
        if not seg.strip():
            continue
        chunks.extend(_slide(seg, target, overlap))
    return [c[:CHUNK_HARD_CAP] for c in chunks if c.strip()]
