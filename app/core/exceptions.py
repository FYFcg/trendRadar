"""统一异常体系"""
from __future__ import annotations

from fastapi import HTTPException, status


class AppException(HTTPException):
    """业务异常基类"""

    def __init__(self, detail: str, status_code: int = status.HTTP_400_BAD_REQUEST):
        super().__init__(status_code=status_code, detail=detail)


class NotImplementedYet(AppException):
    """功能预留尚未实现"""

    def __init__(self, detail: str = "该功能尚未实现"):
        super().__init__(detail=detail, status_code=status.HTTP_501_NOT_IMPLEMENTED)


class ResourceNotFound(AppException):
    def __init__(self, detail: str = "资源未找到"):
        super().__init__(detail=detail, status_code=status.HTTP_404_NOT_FOUND)


class Unauthorized(AppException):
    def __init__(self, detail: str = "未授权访问"):
        super().__init__(detail=detail, status_code=status.HTTP_401_UNAUTHORIZED)


class Forbidden(AppException):
    def __init__(self, detail: str = "禁止访问"):
        super().__init__(detail=detail, status_code=status.HTTP_403_FORBIDDEN)


class ConflictError(AppException):
    def __init__(self, detail: str = "资源冲突"):
        super().__init__(detail=detail, status_code=status.HTTP_409_CONFLICT)