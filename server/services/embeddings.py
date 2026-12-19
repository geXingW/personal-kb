"""嵌入服务（懒加载单例，进程内只初始化一次）。

三种后端（KB_EMBED_BACKEND，见 config.py）：
- real：sentence-transformers 真实模型（auto 模式尝试加载，任何失败进程内降级 off）；
- fake：词袋哈希向量（测试用，零重依赖）——特征 = CJK bigram + 拉丁小写词
  （与 FTS5 bigram 预处理共用 token_segments），md5 取模入桶 +1.0，L2 归一化；
- off：encode 返回 None，检索走 keyword 模式，建档照常写 chunks 表。

真实模型的 query 编码须加 BGE 检索前缀；fake/off 语义上无前后缀差异，不加。
"""
import hashlib
import math
import sys
import threading

from server.config import settings
from server.services.chunker import token_segments

QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


class _OffEmbedder:
    """禁用态：编码恒返回 None（检索降级 keyword，建档仍写 chunks）。"""

    mode = "off"

    def encode(self, texts: list[str]) -> list[list[float]] | None:  # noqa: ARG002
        return None

    def encode_query(self, query: str) -> list[float] | None:  # noqa: ARG002
        return None


class _FakeEmbedder:
    """词袋哈希向量：共享 token 的文本余弦相似度高，测试可验证向量路召回。"""

    mode = "fake"

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in token_segments(text):
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            vec = [x / norm for x in vec]
        return vec

    def encode(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def encode_query(self, query: str) -> list[float]:
        return self._vector(query)


class _RealEmbedder:
    """sentence-transformers 真实模型（bge-small-zh-v1.5，L2 归一化）。"""

    mode = "real"

    def __init__(self, model_name: str, dim: int) -> None:
        import os

        # huggingface.co 直连不通的环境（演示机）默认走镜像；显式配置过的优先
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

        import sentence_transformers
        import torch  # sentence-transformers 的必带依赖，此处必可用

        torch.set_num_threads(min(4, os.cpu_count() or 4))  # CPU 线程数收敛
        self._model = sentence_transformers.SentenceTransformer(model_name)
        self.dim = dim

    def encode(self, texts: list[str]) -> list[list[float]]:
        embs = self._model.encode(list(texts), normalize_embeddings=True)
        return [e.tolist() for e in embs]

    def encode_query(self, query: str) -> list[float]:
        return self.encode([QUERY_PREFIX + query])[0]


def _build() -> _OffEmbedder | _FakeEmbedder | _RealEmbedder:
    backend = settings.embed_backend
    if backend == "off":
        return _OffEmbedder()
    if backend == "fake":
        return _FakeEmbedder(settings.embed_dim)
    # auto：真实模型，任何失败（未安装/下载失败）→ 进程内降级 off，不再重试
    try:
        return _RealEmbedder(settings.embed_model, settings.embed_dim)
    except Exception as e:  # noqa: BLE001 —— 降级路径本身不能炸
        print(
            f"[personalkb] 嵌入模型加载失败（{settings.embed_model}），"
            f"本进程降级为关键词检索；新环境可先跑 docs/scripts/fetch_model.py 预置模型: {e}",
            file=sys.stderr,
        )
        return _OffEmbedder()


_lock = threading.Lock()
_embedder: _OffEmbedder | _FakeEmbedder | _RealEmbedder | None = None


def get_embedder():
    """懒加载单例：进程内只初始化一次（含 auto 失败后的 off 降级）。"""
    global _embedder
    if _embedder is None:
        with _lock:
            if _embedder is None:
                _embedder = _build()
    return _embedder


def embed_available() -> bool:
    """当前进程是否可产出向量（real/fake 为真，off 为假）。"""
    return get_embedder().mode != "off"


def reset_embedder() -> None:
    """测试入口：清空单例，下次访问按当前 settings 重新初始化。"""
    global _embedder
    with _lock:
        _embedder = None
