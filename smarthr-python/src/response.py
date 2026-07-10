"""Unified response wrapper ({code, message, data}).

Frontend axios interceptor expects: {"code": 200, "message": "...", "data": <payload>}
Any non-200 code triggers ElMessage.error(data.message).
"""

from typing import Any, Optional


def success(data: Any = None, message: str = "success") -> dict:
    return {"code": 200, "message": message, "data": data}


def error(message: str = "Request failed", code: int = 400, data: Any = None) -> dict:
    return {"code": code, "message": message, "data": data}


class UnifiedError(Exception):
    """Raise to produce a UnifiedResponse error from anywhere in the code."""

    def __init__(self, message: str = "Request failed", code: int = 400, data: Any = None):
        self.message = message
        self.code = code
        self.data = data
        super().__init__(message)
