"""全局配置：环境变量驱动。

测试中须在导入 server 模块**之前**设置 KB_DB_PATH 等变量（见 tests/conftest.py）。
"""
import os
import secrets
from pathlib import Path


class Settings:
    def __init__(self) -> None:
        # 数据库（SQLite 单文件，见设计文档 §5）
        self.db_path = os.environ.get("KB_DB_PATH", str(Path("data") / "personalkb.db"))

        # JWT（Web 端，24h，见 A3/§9）
        # 未显式配置时使用进程内随机密钥：重启后旧 token 全部失效，生产/长期演示请设置 KB_JWT_SECRET
        self.jwt_secret = os.environ.get("KB_JWT_SECRET") or secrets.token_hex(32)
        self.jwt_expire_hours = int(os.environ.get("KB_JWT_EXPIRE_HOURS", "24"))

        # bcrypt（测试可通过环境变量调低轮数加速）
        self.bcrypt_rounds = int(os.environ.get("KB_BCRYPT_ROUNDS", "12"))

        # 钉钉扫码登录（可选）：配置了企业内部应用凭证才启用，未配置时登录入口自动隐藏。
        # client_id 非机密（本就出现在浏览器跳转 URL 中）；client_secret 仅服务端换证使用——
        # 只从环境变量读取，不要写进代码、不要提交进仓库
        self.dingtalk_client_id = os.environ.get("KB_DINGTALK_CLIENT_ID", "")
        self.dingtalk_client_secret = os.environ.get("KB_DINGTALK_CLIENT_SECRET", "")

        # CORS 白名单（逗号分隔；Web 前端 Vite 开发服务器默认端口）
        self.cors_origins = [
            o.strip()
            for o in os.environ.get(
                "KB_CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173",
            ).split(",")
            if o.strip()
        ]

        # 服务监听。默认只监听本机回环：个人知识库按单机自用设计，不设环境变量时不应暴露到局域网。
        # 这个值同时传给 MCP 的 Streamable HTTP 应用（见 server/mcp_server/app.py）——回环地址会让
        # MCP SDK 自动开启 DNS 重绑定防护，只放行 localhost / 127.0.0.1 / [::1] 的请求。容器或服务器
        # 部署必须显式设 KB_HOST=0.0.0.0：既是绑定到所有网卡，也是让经域名 / 内网 IP 的 MCP 请求通过。
        self.host = os.environ.get("KB_HOST", "127.0.0.1")
        self.port = int(os.environ.get("KB_PORT", "8000"))

        # 嵌入（D3 检索）：模型 / 后端 / 维度（见设计文档 §4、§6）
        # 默认优先用仓库内预置模型（fetch_model.py 下载到 build-assets/，加载零联网、
        # 版本随仓库钉死，与镜像内机制一致）；未预置的新环境回退仓库 id，首次运行自动下载
        _preset_model = Path(__file__).resolve().parents[1] / "build-assets" / "models" / "bge-small-zh-v1.5"
        self.embed_model = os.environ.get(
            "KB_EMBED_MODEL",
            str(_preset_model) if _preset_model.is_dir() else "BAAI/bge-small-zh-v1.5",
        )
        # auto=真实模型（失败进程内降级 off）| fake=测试词袋哈希（无重依赖）| off=禁用（纯 FTS）
        self.embed_backend = os.environ.get("KB_EMBED_BACKEND", "auto")
        self.embed_dim = int(os.environ.get("KB_EMBED_DIM", "512"))


settings = Settings()
