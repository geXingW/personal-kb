"""领域层业务错误：services 层抛出，由两个通道各自映射为统一错误结构。

- REST：app.py 的全局 exception_handler 转为 {"detail": {code, message}}（§8.3）；
- MCP：mcp_server/tools.py 的 _biz 装饰器转为 ToolError（JSON message，错误码同 §8.3）。
"""


class DomainError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
