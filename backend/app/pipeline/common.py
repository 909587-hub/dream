"""流水线公共小工具：进度回调适配与 JS 数值语义辅助。"""

from __future__ import annotations

import inspect
import math
from typing import Any


def noop(_payload: dict[str, Any]) -> None:
    return None


async def report(on_progress: Any, payload: dict[str, Any]) -> None:
    """onProgress 既可能是同步函数（测试/旧调用），也可能是协程函数（JobContext.emit）。"""
    if on_progress is None:
        return
    res = on_progress(payload)
    if inspect.isawaitable(res):
        await res


def js_number(v: Any) -> float:
    """近似 JS 的 Number(v)：无法转换时返回 NaN。"""
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = v.strip()
        if not t:
            return 0.0
        try:
            return float(t)
        except ValueError:
            return math.nan
    if isinstance(v, list):
        if len(v) == 0:
            return 0.0
        if len(v) == 1:
            return js_number(v[0])
        return math.nan
    return math.nan


def js_number_or(v: Any, default: float) -> float:
    """JS 惯用法 `Number(v) || default`。"""
    n = js_number(v)
    if math.isnan(n) or n == 0:
        return default
    return n


def js_round(x: float) -> int:
    """JS Math.round：.5 向正无穷取整。"""
    return math.floor(x + 0.5)


def js_num_out(x: float) -> int | float:
    """整数值输出为 int，避免 JSON 里出现 3.0。"""
    if math.isfinite(x) and float(x).is_integer():
        return int(x)
    return x
