"""搜索能力体检：状态语义与旧版一致，真实状态保存在 app.providers.search 中。

- ready     凭证齐全且未观测到失败
- probed    是否真正发起过检索（未发起时只能说明"凭证齐全"，不能冒充"已开通"）
- degraded  当前是否降级到占位数据
"""

from __future__ import annotations

from app.providers.search import reset_search_state
from app.providers.search import search_status as _search_status

__all__ = ["reset_search_state", "search_status"]


def search_status(cfg=None):  # type: ignore[no-untyped-def]
    return _search_status(cfg)
