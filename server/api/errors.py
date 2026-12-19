"""统一错误结构。

响应体形如 {"detail": {"code": "...", "message": "..."}}，
HTTP 状态码约定见设计文档 §8.3（400/401/403/404/413/429）。
"""
from fastapi import HTTPException


def api_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})
