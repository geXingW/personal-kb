"""预下载嵌入模型到 build-assets/（一次性，幂等）。

镜像构建不访问 HF：Dockerfile 直接 COPY build-assets/models/<模型名> 进镜像。
新环境（新开发机 / 干净 CI）首次执行本脚本即可；已存在完整文件时直接跳过，
CI 把 build-assets/ 配成缓存后重跑安全。

用法（仓库根目录，-X utf8 避免 Windows 控制台中文编码问题）：
    python -X utf8 docs/scripts/fetch_model.py

依赖：pip install huggingface_hub（无需 torch / sentence-transformers）
网络：默认走 hf-mirror（国内直连 huggingface.co 不通）；可用环境变量
      HF_ENDPOINT 覆盖镜像地址，或 HTTPS_PROXY 走代理。
"""
import os
import shutil
import sys
from pathlib import Path

DEFAULT_MODEL_ID = "BAAI/bge-small-zh-v1.5"

# sentence-transformers 加载所需的最小文件集（下载后据此自检完整性）
_REQUIRED_FILES = (
    "config.json",
    "modules.json",
    "sentence_bert_config.json",
    "tokenizer_config.json",
    "vocab.txt",
    "1_Pooling/config.json",
)
_WEIGHT_FILES = ("model.safetensors", "pytorch_model.bin")  # 取其一，safetensors 优先

# 只取 sentence-transformers 需要的文件（排除 onnx/ 等无关产物）；
# 权重文件按仓库实际有的取一种，避免 safetensors/bin 双份各占 95MB
_BASE_PATTERNS = ("*.json", "*.txt")


def _missing(target: Path) -> list[str]:
    miss = [f for f in _REQUIRED_FILES if not (target / f).is_file()]
    if not any((target / w).is_file() for w in _WEIGHT_FILES):
        miss.append(f"权重文件（{' / '.join(_WEIGHT_FILES)}）")
    return miss


def main() -> int:
    model_id = os.environ.get("KB_EMBED_MODEL_ID", DEFAULT_MODEL_ID)
    # 仓库根目录/build-assets/models/<模型名>（与 Dockerfile 的 COPY 路径对应）
    target = Path(__file__).resolve().parents[2] / "build-assets" / "models" / model_id.split("/")[-1]

    # 幂等：文件齐全即跳过（CI 缓存命中场景）
    miss = _missing(target)
    if not miss:
        size_mb = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / 1e6
        print(f"[fetch_model] {model_id} 已就绪：{target}（{size_mb:.0f} MB），跳过下载")
        return 0

    # 国内网络默认走镜像；显式配置过的优先
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

    try:
        from huggingface_hub import HfApi, snapshot_download
    except ImportError:
        print("[fetch_model] 缺少依赖：pip install huggingface_hub", file=sys.stderr)
        return 1

    # 权重二选一：仓库有 safetensors 就不拉 pytorch_model.bin（sentence-transformers 优先加载前者）
    api = HfApi()
    repo_files = api.list_repo_files(repo_id=model_id)
    weight = next((w for w in _WEIGHT_FILES if w in repo_files), None)
    if weight is None:
        print(f"[fetch_model] 仓库 {model_id} 无权重文件（{_WEIGHT_FILES}）", file=sys.stderr)
        return 1

    print(f"[fetch_model] 下载 {model_id} → {target}（endpoint: {os.environ['HF_ENDPOINT']}，权重：{weight}）")
    try:
        snapshot_download(
            repo_id=model_id,
            local_dir=str(target),
            allow_patterns=_BASE_PATTERNS + (weight,),
        )
    except Exception as e:  # noqa: BLE001 —— 网络问题原样报给调用方（CI）
        print(f"[fetch_model] 下载失败：{e}", file=sys.stderr)
        return 1

    miss = _missing(target)
    if miss:
        print(f"[fetch_model] 下载完成但缺少文件：{miss}", file=sys.stderr)
        return 1

    # 清掉 hub 的下载元数据（.cache/），build-assets/ 只保留镜像需要的内容
    shutil.rmtree(target / ".cache", ignore_errors=True)

    size_mb = sum(p.stat().st_size for p in target.rglob("*") if p.is_file()) / 1e6
    print(f"[fetch_model] 完成：{target}（{size_mb:.0f} MB），可执行 docker build")
    return 0


if __name__ == "__main__":
    sys.exit(main())
