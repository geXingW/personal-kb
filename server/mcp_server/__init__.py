"""远程 MCP Server（D4）：Streamable HTTP，挂载在主应用 /mcp（设计文档 §8.2）。

对外仅两个入口（根入口 app.py 使用）：
- register_mcp(app)：注册认证 middleware + mount("/mcp")；
- mcp_lifespan(app)：嵌进 FastAPI lifespan，运行 MCP session manager。
"""
from server.mcp_server.app import mcp_lifespan, register_mcp

__all__ = ["register_mcp", "mcp_lifespan"]
