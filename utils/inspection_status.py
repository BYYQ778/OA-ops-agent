"""Shared classification for persisted inspection rows and live dashboard cards."""
from __future__ import annotations

import re

_ERROR = re.compile(r"\[(严重|异常|错误)\]|(?:NGINX|OA)_STOPPED|PORT_DOWN:")
_UNCONFIRMED = re.compile(
    r"\[(告警|未知)\]|无数据|解析失败|未检测到(?!\s*异常)|未安装|未运行|需独立验证|不可用|检测跳过"
)


def classify_result(text: str) -> str:
    if _ERROR.search(text):
        return "error"
    if not text.strip() or _UNCONFIRMED.search(text):
        return "warning"
    return "normal"
